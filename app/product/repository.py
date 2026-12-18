"""DynamoDB access for the Products table.

Keys: PK ``product_id``.
GSIs: ``category-price-index`` (category_id + price) and
``category-created-index`` (category_id + created_at).
"""

from decimal import Decimal

from boto3.dynamodb.conditions import Attr, Key
from botocore.exceptions import ClientError

from app.core.config import get_settings
from app.core.database import (
    build_update_expression,
    get_dynamodb_resource,
    get_table,
    serialize_item,
    serialize_values,
)
from app.core.exceptions import NotFoundError

CATEGORY_PRICE_INDEX = "category-price-index"
CATEGORY_CREATED_INDEX = "category-created-index"


def get_products_table():
    """Return the Products table resource.

    Returns:
        Table: The boto3 Table object.
    """
    return get_table(get_settings().products_table)


def find_product_by_id(product_id: str) -> dict | None:
    """Read one product by id.

    Args:
        product_id: The product id.

    Returns:
        dict | None: The product, or None if not found.
    """
    response = get_products_table().get_item(Key={"product_id": product_id})
    return response.get("Item")


def update_product_fields(product_id: str, fields: dict) -> dict:
    """Update some fields of an existing product.

    Args:
        product_id: The product id.
        fields: Attribute names and new values.

    Returns:
        dict: The product after the update.

    Raises:
        NotFoundError: If the product does not exist.
    """
    try:
        response = get_products_table().update_item(
            Key={"product_id": product_id},
            ConditionExpression=Attr("product_id").exists(),
            ReturnValues="ALL_NEW",
            **build_update_expression(fields),
        )
    except ClientError as error:
        if error.response["Error"]["Code"] == "ConditionalCheckFailedException":
            raise NotFoundError(f"Product {product_id} was not found.") from error
        raise
    return response["Attributes"]


def category_has_products(category_id: str) -> bool:
    """Check whether any product belongs to a category.

    Args:
        category_id: The category id.

    Returns:
        bool: True when at least one product uses the category.
    """
    response = get_products_table().query(
        IndexName=CATEGORY_CREATED_INDEX,
        KeyConditionExpression=Key("category_id").eq(category_id),
        Limit=1,
        Select="COUNT",
    )
    return response.get("Count", 0) > 0


def build_filter_expression(
    size: str | None,
    color: str | None,
    brand: str | None,
    search: str | None,
    include_inactive: bool,
    price_condition=None,
):
    """Combine the optional product filters into one DynamoDB filter.

    Args:
        size: Size that must be available.
        color: Color that must be available.
        brand: Exact brand name.
        search: Text to look for in name, brand, tags and description.
        include_inactive: When False only active products are returned.
        price_condition: Extra price condition used when scanning.

    Returns:
        ConditionBase | None: The filter, or None when there are no filters.
    """
    conditions = []
    if not include_inactive:
        conditions.append(Attr("is_active").eq(True))
    if size:
        conditions.append(Attr("size_keys").contains(size.lower()))
    if color:
        conditions.append(Attr("color_keys").contains(color.lower()))
    if brand:
        conditions.append(Attr("brand_key").eq(brand.lower()))
    if search:
        conditions.append(Attr("search_text").contains(search.lower()))
    if price_condition is not None:
        conditions.append(price_condition)

    if not conditions:
        return None
    combined = conditions[0]
    for condition in conditions[1:]:
        combined = combined & condition
    return combined


def build_price_key_condition(category_id: str, min_price: float | None, max_price: float | None):
    """Build the key condition for the category-price index.

    Args:
        category_id: The category to query.
        min_price: Lowest price, or None.
        max_price: Highest price, or None.

    Returns:
        ConditionBase: The key condition.
    """
    condition = Key("category_id").eq(category_id)
    if min_price is not None and max_price is not None:
        return condition & Key("price").between(Decimal(str(min_price)), Decimal(str(max_price)))
    if min_price is not None:
        return condition & Key("price").gte(Decimal(str(min_price)))
    if max_price is not None:
        return condition & Key("price").lte(Decimal(str(max_price)))
    return condition


def build_price_filter(min_price: float | None, max_price: float | None):
    """Build a price filter for scans and created_at queries.

    Args:
        min_price: Lowest price, or None.
        max_price: Highest price, or None.

    Returns:
        ConditionBase | None: The filter, or None when no price limit is set.
    """
    if min_price is not None and max_price is not None:
        return Attr("price").between(Decimal(str(min_price)), Decimal(str(max_price)))
    if min_price is not None:
        return Attr("price").gte(Decimal(str(min_price)))
    if max_price is not None:
        return Attr("price").lte(Decimal(str(max_price)))
    return None


def search_products(
    category_id: str | None,
    size: str | None,
    color: str | None,
    brand: str | None,
    min_price: float | None,
    max_price: float | None,
    search: str | None,
    sort_by: str,
    ascending: bool,
    include_inactive: bool,
    limit: int,
    start_key: dict | None,
) -> tuple[list[dict], dict | None]:
    """Find products using the best access pattern for the filters.

    With a category the GSIs are queried (sorted by price or date).
    Without a category the table is scanned with filters.
    DynamoDB applies ``Limit`` before filters, so this keeps reading until
    it has ``limit`` matches or the data runs out.

    Args:
        category_id: Category to search in, or None for all.
        size: Size filter.
        color: Color filter.
        brand: Brand filter.
        min_price: Lowest price.
        max_price: Highest price.
        search: Free text search.
        sort_by: "price" or "created_at" (only used with a category).
        ascending: Sort direction (only used with a category).
        include_inactive: Include hidden products.
        limit: Max number of products to return.
        start_key: Where the previous page stopped.

    Returns:
        tuple: The products and the key for the next page.
    """
    table = get_products_table()
    request = {}

    if category_id and sort_by == "price":
        request["IndexName"] = CATEGORY_PRICE_INDEX
        request["KeyConditionExpression"] = build_price_key_condition(category_id, min_price, max_price)
        request["ScanIndexForward"] = ascending
        price_filter = None
    elif category_id:
        request["IndexName"] = CATEGORY_CREATED_INDEX
        request["KeyConditionExpression"] = Key("category_id").eq(category_id)
        request["ScanIndexForward"] = ascending
        price_filter = build_price_filter(min_price, max_price)
    else:
        price_filter = build_price_filter(min_price, max_price)

    filter_expression = build_filter_expression(size, color, brand, search, include_inactive, price_filter)
    if filter_expression is not None:
        request["FilterExpression"] = filter_expression

    products = []
    last_key = start_key
    while True:
        request["Limit"] = limit - len(products)
        if last_key:
            request["ExclusiveStartKey"] = last_key
        if category_id:
            response = table.query(**request)
        else:
            response = table.scan(**request)

        products.extend(response.get("Items", []))
        last_key = response.get("LastEvaluatedKey")
        if not last_key or len(products) >= limit:
            break

    return products, last_key


def build_put_product_action(item: dict, expected_updated_at: str | None = None) -> dict:
    """Build a transaction action that saves a full product record.

    Args:
        item: The product record.
        expected_updated_at: When set, the save only works if the stored
            product still has this ``updated_at`` (optimistic locking).
            When None, the product must not exist yet.

    Returns:
        dict: A TransactWriteItems ``Put`` action.
    """
    action = {
        "TableName": get_settings().products_table,
        "Item": serialize_item(item),
    }
    if expected_updated_at is None:
        action["ConditionExpression"] = "attribute_not_exists(product_id)"
    else:
        action["ConditionExpression"] = "updated_at = :expected_updated_at"
        action["ExpressionAttributeValues"] = serialize_values({":expected_updated_at": expected_updated_at})
    return {"Put": action}


def build_delete_product_action(product_id: str) -> dict:
    """Build a transaction action that deletes a product.

    Args:
        product_id: The product id.

    Returns:
        dict: A TransactWriteItems ``Delete`` action.
    """
    return {
        "Delete": {
            "TableName": get_settings().products_table,
            "Key": serialize_values({"product_id": product_id}),
            "ConditionExpression": "attribute_exists(product_id)",
        }
    }


def batch_find_products(product_ids: list[str]) -> dict[str, dict]:
    """Read many products at once.

    Args:
        product_ids: Product ids to read (duplicates are fine).

    Returns:
        dict[str, dict]: Products keyed by product id. Missing ids are left out.
    """
    table_name = get_settings().products_table
    unique_ids = list(dict.fromkeys(product_ids))
    found = {}
    for start in range(0, len(unique_ids), 100):
        keys = []
        for product_id in unique_ids[start:start + 100]:
            keys.append({"product_id": product_id})
        request = {table_name: {"Keys": keys}}
        while request:
            response = get_dynamodb_resource().batch_get_item(RequestItems=request)
            for item in response["Responses"].get(table_name, []):
                found[item["product_id"]] = item
            request = response.get("UnprocessedKeys") or None
    return found
