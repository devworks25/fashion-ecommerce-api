"""Cart rules: validate variants and stock, keep prices current, calculate totals."""

from decimal import ROUND_HALF_UP, Decimal

from app.cart import repository
from app.cart.schemas import CartItemAdd, CartItemResponse, CartResponse
from app.core.database import utc_now_iso
from app.core.exceptions import BadRequestError, NotFoundError, OutOfStockError
from app.inventory import service as inventory_service
from app.product import repository as product_repository
from app.product import service as product_service
from app.store_config.service import get_store_rules

CENT = Decimal("0.01")


def round_money(amount: Decimal) -> Decimal:
    """Round a money amount to 2 decimal places.

    Args:
        amount: The amount.

    Returns:
        Decimal: The rounded amount.
    """
    return amount.quantize(CENT, rounding=ROUND_HALF_UP)


def find_active_variant(product_id: str, sku: str) -> tuple[dict, dict]:
    """Find a product and one of its variants, both must be sellable.

    Args:
        product_id: The product id.
        sku: The variant SKU.

    Returns:
        tuple[dict, dict]: The product record and the variant.

    Raises:
        NotFoundError: If the product or SKU does not exist or is inactive.
    """
    product = product_repository.find_product_by_id(product_id)
    if product is None or not product.get("is_active", True):
        raise NotFoundError(f"Product {product_id} is not available.")
    variant = product_service.find_variant(product, sku)
    if variant is None:
        raise NotFoundError(f"SKU {sku} does not belong to product {product_id}.")
    return product, variant


def ensure_stock(sku: str, quantity: int) -> None:
    """Make sure the wanted quantity is in stock.

    Args:
        sku: The SKU.
        quantity: Units wanted.

    Raises:
        OutOfStockError: If there are not enough units.
    """
    available = inventory_service.get_available_quantities([sku])[sku]
    if available < quantity:
        raise OutOfStockError(
            f"Only {available} unit(s) of {sku} are in stock.",
            details={"sku": sku, "requested": quantity, "available": available},
        )


def get_cart(customer_id: str) -> CartResponse:
    """Return the cart priced with current product prices and stock.

    Lines whose product was removed, hidden or sold out stay in the cart
    but are marked ``is_available = false`` and left out of the subtotal.

    Args:
        customer_id: The Okta user id.

    Returns:
        CartResponse: Cart lines and totals.
    """
    rows = repository.find_cart_items(customer_id)
    product_ids = []
    skus = []
    for row in rows:
        product_ids.append(row["product_id"])
        skus.append(row["sku"])

    products = product_repository.batch_find_products(product_ids)
    stock = inventory_service.get_available_quantities(skus)

    lines = []
    subtotal = Decimal("0")
    item_count = 0
    can_checkout = len(rows) > 0
    for row in sorted(rows, key=get_added_at):
        quantity = int(row["quantity"])
        product = products.get(row["product_id"])
        variant = None
        if product and product.get("is_active", True):
            variant = product_service.find_variant(product, row["sku"])

        available_quantity = stock.get(row["sku"], 0)
        is_available = variant is not None and available_quantity >= quantity
        unit_price = Decimal(str(product["price"])) if variant else Decimal(str(row["unit_price"]))
        line_total = round_money(unit_price * quantity)

        if is_available:
            subtotal += line_total
            item_count += quantity
        else:
            can_checkout = False

        image_url = row.get("image_url")
        name = row["name"]
        if variant:
            name = product["name"]
            if product.get("image_urls"):
                image_url = product["image_urls"][0]

        lines.append(
            CartItemResponse(
                sku=row["sku"],
                product_id=row["product_id"],
                name=name,
                size=row["size"],
                color=row["color"],
                image_url=image_url,
                unit_price=float(unit_price),
                quantity=quantity,
                line_total=float(line_total),
                is_available=is_available,
                available_quantity=available_quantity,
                added_at=row["added_at"],
            )
        )

    return CartResponse(
        customer_id=customer_id,
        items=lines,
        item_count=item_count,
        subtotal=float(round_money(subtotal)),
        currency=get_store_rules().currency,
        can_checkout=can_checkout,
    )


def get_added_at(row: dict) -> str:
    """Sort helper that returns when a cart line was added.

    Args:
        row: A cart line.

    Returns:
        str: The ``added_at`` timestamp.
    """
    return row.get("added_at", "")


def add_item(customer_id: str, data: CartItemAdd) -> CartResponse:
    """Add a variant to the cart, or increase its quantity if already there.

    Args:
        customer_id: The Okta user id.
        data: Product, SKU and quantity.

    Returns:
        CartResponse: The updated cart.

    Raises:
        BadRequestError: If the cart is full or the quantity is too high.
    """
    product, variant = find_active_variant(data.product_id, data.sku)
    existing = repository.find_cart_item(customer_id, data.sku)
    now = utc_now_iso()

    if existing:
        new_quantity = int(existing["quantity"]) + data.quantity
        if new_quantity > 10:
            raise BadRequestError("You can buy at most 10 units of one item.")
        ensure_stock(data.sku, new_quantity)
        repository.update_cart_quantity(customer_id, data.sku, new_quantity, now, int(existing["quantity"]))
        return get_cart(customer_id)

    max_cart_lines = get_store_rules().max_cart_lines
    if len(repository.find_cart_items(customer_id)) >= max_cart_lines:
        raise BadRequestError(f"Your cart can hold up to {max_cart_lines} different items.")
    ensure_stock(data.sku, data.quantity)

    image_url = None
    if product.get("image_urls"):
        image_url = product["image_urls"][0]
    repository.save_cart_item(
        {
            "customer_id": customer_id,
            "sku": data.sku,
            "product_id": data.product_id,
            "name": product["name"],
            "size": variant["size"],
            "color": variant["color"],
            "image_url": image_url,
            "unit_price": product["price"],
            "quantity": data.quantity,
            "added_at": now,
            "updated_at": now,
        }
    )
    return get_cart(customer_id)


def update_item_quantity(customer_id: str, sku: str, quantity: int) -> CartResponse:
    """Set the quantity of a cart line.

    Args:
        customer_id: The Okta user id.
        sku: The SKU of the line.
        quantity: The new quantity.

    Returns:
        CartResponse: The updated cart.
    """
    existing = repository.find_cart_item(customer_id, sku)
    if existing is None:
        raise NotFoundError(f"SKU {sku} is not in your cart.")
    if quantity > int(existing["quantity"]):
        ensure_stock(sku, quantity)
    repository.update_cart_quantity(customer_id, sku, quantity, utc_now_iso(), int(existing["quantity"]))
    return get_cart(customer_id)


def remove_item(customer_id: str, sku: str) -> CartResponse:
    """Remove a line from the cart.

    Args:
        customer_id: The Okta user id.
        sku: The SKU of the line.

    Returns:
        CartResponse: The updated cart.
    """
    repository.delete_cart_item(customer_id, sku)
    return get_cart(customer_id)


def clear_cart(customer_id: str) -> CartResponse:
    """Remove every line from the cart.

    Args:
        customer_id: The Okta user id.

    Returns:
        CartResponse: The empty cart.
    """
    repository.delete_all_cart_items(customer_id)
    return get_cart(customer_id)


def build_checkout_delete_actions(customer_id: str, quantities_by_sku: dict[str, int]) -> list[dict]:
    """Build transaction actions that empty the cart during checkout.

    Args:
        customer_id: The Okta user id.
        quantities_by_sku: The quantity of each line that was ordered.

    Returns:
        list[dict]: One conditional ``Delete`` action per cart line.
    """
    actions = []
    for sku, quantity in quantities_by_sku.items():
        actions.append(repository.build_delete_cart_item_action(customer_id, sku, quantity))
    return actions
