"""Business rules for fashion products: create, filter by size/color/category, search."""

import re

from app.category import repository as category_repository
from app.core.database import (
    decode_page_token,
    encode_page_token,
    generate_id,
    run_transaction,
    utc_now_iso,
)
from app.core.exceptions import BadRequestError, ConflictError, NotFoundError
from app.inventory import service as inventory_service
from app.product import repository
from app.product.schemas import (
    ProductCreate,
    ProductFilters,
    ProductListResponse,
    ProductResponse,
    ProductUpdate,
    Variant,
    VariantCreate,
)
from app.store_config.service import get_store_rules

SEARCH_FIELDS = ["name", "brand", "description", "material"]


def make_sku_part(text: str) -> str:
    """Turn text into an upper case SKU part, for example "Navy Blue" -> "NAVY-BLUE".

    Args:
        text: Size, color or any other text.

    Returns:
        str: Upper case letters, digits and dashes only.
    """
    return re.sub(r"[^A-Z0-9]+", "-", text.upper()).strip("-")


def build_sku(product_id: str, size: str, color: str) -> str:
    """Create a readable SKU for a product variant.

    Args:
        product_id: The product id.
        size: Variant size.
        color: Variant color.

    Returns:
        str: For example "A1B2C3-NAVY-BLUE-M".
    """
    prefix = product_id.replace("-", "")[:6].upper()
    return f"{prefix}-{make_sku_part(color)}-{make_sku_part(size)}"[:64]


def build_unique_list(values: list[str]) -> list[str]:
    """Remove duplicates from a list while keeping the original order.

    Args:
        values: Values that may repeat.

    Returns:
        list[str]: Each value once.
    """
    unique = []
    for value in values:
        if value not in unique:
            unique.append(value)
    return unique


def add_derived_fields(item: dict) -> dict:
    """Fill the helper fields used for filtering and search.

    Adds ``sizes``, ``colors``, lower case ``size_keys``/``color_keys``,
    ``brand_key`` and ``search_text`` from the main product fields.

    Args:
        item: The product record.

    Returns:
        dict: The same record with helper fields set.
    """
    sizes = []
    colors = []
    for variant in item["variants"]:
        sizes.append(variant["size"])
        colors.append(variant["color"])
    item["sizes"] = build_unique_list(sizes)
    item["colors"] = build_unique_list(colors)

    size_keys = []
    for size in item["sizes"]:
        size_keys.append(size.lower())
    color_keys = []
    for color in item["colors"]:
        color_keys.append(color.lower())
    item["size_keys"] = size_keys
    item["color_keys"] = color_keys

    if item.get("brand"):
        item["brand_key"] = item["brand"].lower()
    else:
        item.pop("brand_key", None)

    search_parts = []
    for field_name in SEARCH_FIELDS:
        if item.get(field_name):
            search_parts.append(str(item[field_name]))
    search_parts.extend(item.get("tags", []))
    search_parts.extend(item["colors"])
    item["search_text"] = " ".join(search_parts).lower()
    return item


def build_product_response(item: dict) -> ProductResponse:
    """Convert a product record into the API model.

    Args:
        item: The product record from DynamoDB.

    Returns:
        ProductResponse: The product as returned by the API.
    """
    variants = []
    for variant in item.get("variants", []):
        variants.append(Variant(sku=variant["sku"], size=variant["size"], color=variant["color"]))

    return ProductResponse(
        product_id=item["product_id"],
        name=item["name"],
        description=item.get("description"),
        category_id=item["category_id"],
        brand=item.get("brand"),
        price=float(item["price"]),
        compare_at_price=float(item["compare_at_price"]) if item.get("compare_at_price") else None,
        currency=get_store_rules().currency,
        material=item.get("material"),
        tags=item.get("tags", []),
        image_urls=item.get("image_urls", []),
        is_active=item.get("is_active", True),
        sizes=item.get("sizes", []),
        colors=item.get("colors", []),
        variants=variants,
        created_at=item["created_at"],
        updated_at=item["updated_at"],
    )


def ensure_category_exists(category_id: str) -> None:
    """Make sure a category exists before linking a product to it.

    Args:
        category_id: The category id.

    Raises:
        BadRequestError: If the category does not exist.
    """
    if category_repository.find_category_by_id(category_id) is None:
        raise BadRequestError(f"Category {category_id} does not exist.")


def build_variant_record(product_id: str, variant: VariantCreate) -> dict:
    """Create the saved form of a new variant.

    Args:
        product_id: The product id, used to build the SKU.
        variant: The variant data.

    Returns:
        dict: The variant with its SKU.
    """
    sku = variant.sku.upper() if variant.sku else build_sku(product_id, variant.size, variant.color)
    return {"sku": sku, "size": variant.size, "color": variant.color}


def create_product(data: ProductCreate) -> ProductResponse:
    """Create a product and the stock records for all its variants.

    The product and every stock record are written in one transaction, so a
    product never exists without its stock rows.

    Args:
        data: The product details and variants.

    Returns:
        ProductResponse: The created product.

    Raises:
        ConflictError: If one of the SKUs is already used.
    """
    ensure_category_exists(data.category_id)
    if data.compare_at_price is not None and data.compare_at_price < data.price:
        raise BadRequestError("compare_at_price must be greater than or equal to price.")

    product_id = generate_id()
    now = utc_now_iso()
    variants = []
    stock_by_sku = {}
    for variant in data.variants:
        record = build_variant_record(product_id, variant)
        if record["sku"] in stock_by_sku:
            raise BadRequestError(f"SKU {record['sku']} is listed twice.")
        variants.append(record)
        stock_by_sku[record["sku"]] = variant.initial_stock

    item = data.model_dump(exclude={"variants"})
    item.update(
        {
            "product_id": product_id,
            "variants": variants,
            "created_at": now,
            "updated_at": now,
        }
    )
    add_derived_fields(item)

    actions = [repository.build_put_product_action(item)]
    actions.extend(inventory_service.build_new_stock_actions(product_id, stock_by_sku))
    run_transaction(actions, ConflictError, "One of the SKUs is already used by another product.")
    return build_product_response(item)


def find_product_record(product_id: str) -> dict:
    """Read a product record or fail.

    Args:
        product_id: The product id.

    Returns:
        dict: The product record.

    Raises:
        NotFoundError: If the product does not exist.
    """
    item = repository.find_product_by_id(product_id)
    if item is None:
        raise NotFoundError(f"Product {product_id} was not found.")
    return item


def get_product(product_id: str) -> ProductResponse:
    """Return one product.

    Args:
        product_id: The product id.

    Returns:
        ProductResponse: The product.
    """
    return build_product_response(find_product_record(product_id))


def find_variant(product: dict, sku: str) -> dict | None:
    """Find a variant of a product by SKU.

    Args:
        product: The product record.
        sku: The SKU to look for.

    Returns:
        dict | None: The variant, or None if the product has no such SKU.
    """
    for variant in product.get("variants", []):
        if variant["sku"] == sku:
            return variant
    return None


def list_products(filters: ProductFilters) -> ProductListResponse:
    """List products that match the filters.

    Args:
        filters: Category, size, color, brand, price, search and sorting options.

    Returns:
        ProductListResponse: Matching products and the next page token.
    """
    if filters.min_price is not None and filters.max_price is not None:
        if filters.min_price > filters.max_price:
            raise BadRequestError("min_price cannot be greater than max_price.")

    items, last_key = repository.search_products(
        category_id=filters.category_id,
        size=filters.size,
        color=filters.color,
        brand=filters.brand,
        min_price=filters.min_price,
        max_price=filters.max_price,
        search=filters.search,
        sort_by=filters.sort_by.value,
        ascending=filters.sort_direction.value == "asc",
        include_inactive=filters.include_inactive,
        limit=filters.limit,
        start_key=decode_page_token(filters.next_token),
    )

    products = []
    for item in items:
        products.append(build_product_response(item))
    return ProductListResponse(items=products, next_token=encode_page_token(last_key))


def update_product(product_id: str, data: ProductUpdate) -> ProductResponse:
    """Update a product with the fields that were sent.

    Args:
        product_id: The product id.
        data: The fields to change.

    Returns:
        ProductResponse: The updated product.
    """
    changes = data.model_dump(exclude_unset=True)
    current = find_product_record(product_id)
    if not changes:
        return build_product_response(current)

    if changes.get("category_id"):
        ensure_category_exists(changes["category_id"])
    for required_field in ["name", "category_id", "price", "is_active"]:
        if required_field in changes and changes[required_field] is None:
            raise BadRequestError(f"{required_field} cannot be empty.")

    merged = dict(current)
    merged.update(changes)
    if merged.get("compare_at_price") is not None and merged["compare_at_price"] < merged["price"]:
        raise BadRequestError("compare_at_price must be greater than or equal to price.")

    add_derived_fields(merged)
    fields_to_save = dict(changes)
    for derived_field in ["search_text", "brand_key"]:
        fields_to_save[derived_field] = merged.get(derived_field)
    fields_to_save["updated_at"] = utc_now_iso()

    item = repository.update_product_fields(product_id, fields_to_save)
    return build_product_response(item)


def add_variant(product_id: str, data: VariantCreate) -> ProductResponse:
    """Add a new size/color variant to a product and create its stock record.

    Args:
        product_id: The product id.
        data: The new variant.

    Returns:
        ProductResponse: The product with the new variant.

    Raises:
        ConflictError: If the variant or SKU already exists.
    """
    current = find_product_record(product_id)
    for variant in current["variants"]:
        same_size = variant["size"].lower() == data.size.lower()
        same_color = variant["color"].lower() == data.color.lower()
        if same_size and same_color:
            raise ConflictError(f"Variant {data.size}/{data.color} already exists.")

    record = build_variant_record(product_id, data)
    item = dict(current)
    item["variants"] = list(current["variants"]) + [record]
    item["updated_at"] = utc_now_iso()
    add_derived_fields(item)

    actions = [repository.build_put_product_action(item, expected_updated_at=current["updated_at"])]
    actions.extend(inventory_service.build_new_stock_actions(product_id, {record["sku"]: data.initial_stock}))
    run_transaction(actions, ConflictError, "The SKU is already used, or the product was changed. Try again.")
    return build_product_response(item)


def delete_product(product_id: str) -> None:
    """Delete a product and the stock records of all its variants.

    Args:
        product_id: The product id.
    """
    current = find_product_record(product_id)
    skus = []
    for variant in current["variants"]:
        skus.append(variant["sku"])

    actions = [repository.build_delete_product_action(product_id)]
    actions.extend(inventory_service.build_delete_actions(skus))
    run_transaction(actions, NotFoundError, f"Product {product_id} was not found.")
