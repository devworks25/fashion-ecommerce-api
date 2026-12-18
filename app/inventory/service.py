"""Stock checks, restocking and the stock actions used at checkout."""

from app.core.database import utc_now_iso
from app.core.exceptions import NotFoundError
from app.inventory import repository
from app.inventory.schemas import StockCheckItem, StockCheckResponse, StockCheckResult, StockResponse


def build_stock_response(item: dict) -> StockResponse:
    """Convert a stock record into the API model.

    Args:
        item: The stock record from DynamoDB.

    Returns:
        StockResponse: The stock as returned by the API.
    """
    quantity = int(item.get("quantity_available", 0))
    return StockResponse(
        sku=item["sku"],
        product_id=item["product_id"],
        quantity_available=quantity,
        in_stock=quantity > 0,
        updated_at=item["updated_at"],
    )


def get_stock(sku: str) -> StockResponse:
    """Return the stock of one SKU.

    Args:
        sku: The SKU.

    Returns:
        StockResponse: The stock.

    Raises:
        NotFoundError: If the SKU does not exist.
    """
    item = repository.find_stock(sku)
    if item is None:
        raise NotFoundError(f"SKU {sku} was not found.")
    return build_stock_response(item)


def get_product_stock(product_id: str) -> list[StockResponse]:
    """Return the stock of every variant of a product.

    Args:
        product_id: The product id.

    Returns:
        list[StockResponse]: Stock per SKU, sorted by SKU.
    """
    results = []
    for item in repository.find_stock_for_product(product_id):
        results.append(build_stock_response(item))
    results.sort(key=get_sku_sort_key)
    return results


def get_sku_sort_key(stock: StockResponse) -> str:
    """Sort helper that returns the SKU.

    Args:
        stock: A stock record.

    Returns:
        str: The SKU.
    """
    return stock.sku


def get_available_quantities(skus: list[str]) -> dict[str, int]:
    """Return the units in stock for many SKUs.

    Args:
        skus: The SKUs to read.

    Returns:
        dict[str, int]: Units in stock per SKU. Unknown SKUs have 0.
    """
    records = repository.batch_find_stock(skus)
    quantities = {}
    for sku in skus:
        record = records.get(sku)
        if record is None:
            quantities[sku] = 0
        else:
            quantities[sku] = int(record.get("quantity_available", 0))
    return quantities


def check_availability(items: list[StockCheckItem]) -> StockCheckResponse:
    """Check whether every requested quantity is in stock.

    Args:
        items: SKUs and the quantities needed.

    Returns:
        StockCheckResponse: Availability per SKU and overall.
    """
    requested_totals = {}
    for item in items:
        requested_totals[item.sku] = requested_totals.get(item.sku, 0) + item.quantity

    available = get_available_quantities(list(requested_totals))
    results = []
    all_available = True
    for sku, requested in requested_totals.items():
        is_available = available[sku] >= requested
        if not is_available:
            all_available = False
        results.append(
            StockCheckResult(sku=sku, requested=requested, available=available[sku], is_available=is_available)
        )
    return StockCheckResponse(all_available=all_available, items=results)


def restock(sku: str, quantity: int) -> StockResponse:
    """Add units to a SKU.

    Args:
        sku: The SKU.
        quantity: Units to add.

    Returns:
        StockResponse: The stock after restocking.
    """
    item = repository.add_stock(sku, quantity, utc_now_iso())
    return build_stock_response(item)


def set_stock_level(sku: str, quantity: int) -> StockResponse:
    """Set the exact stock of a SKU.

    Args:
        sku: The SKU.
        quantity: The new stock level.

    Returns:
        StockResponse: The stock after the change.
    """
    item = repository.set_stock(sku, quantity, utc_now_iso())
    return build_stock_response(item)


def build_new_stock_actions(product_id: str, stock_by_sku: dict[str, int]) -> list[dict]:
    """Build transaction actions that create stock records for new SKUs.

    Args:
        product_id: The product the SKUs belong to.
        stock_by_sku: Starting units per SKU.

    Returns:
        list[dict]: One ``Put`` action per SKU.
    """
    now = utc_now_iso()
    actions = []
    for sku, quantity in stock_by_sku.items():
        record = {"sku": sku, "product_id": product_id, "quantity_available": quantity, "updated_at": now}
        actions.append(repository.build_create_stock_action(record))
    return actions


def build_deduct_actions(quantities_by_sku: dict[str, int]) -> list[dict]:
    """Build transaction actions that safely remove stock at checkout.

    Args:
        quantities_by_sku: Units to remove per SKU.

    Returns:
        list[dict]: One conditional ``Update`` action per SKU.
    """
    now = utc_now_iso()
    actions = []
    for sku, quantity in quantities_by_sku.items():
        actions.append(repository.build_deduct_stock_action(sku, quantity, now))
    return actions


def build_return_actions(quantities_by_sku: dict[str, int]) -> list[dict]:
    """Build transaction actions that put stock back after a cancellation.

    Args:
        quantities_by_sku: Units to return per SKU.

    Returns:
        list[dict]: One ``Update`` action per SKU.
    """
    now = utc_now_iso()
    actions = []
    for sku, quantity in quantities_by_sku.items():
        actions.append(repository.build_return_stock_action(sku, quantity, now))
    return actions


def build_delete_actions(skus: list[str]) -> list[dict]:
    """Build transaction actions that delete stock records.

    Args:
        skus: The SKUs to delete.

    Returns:
        list[dict]: One ``Delete`` action per SKU.
    """
    actions = []
    for sku in skus:
        actions.append(repository.build_delete_stock_action(sku))
    return actions
