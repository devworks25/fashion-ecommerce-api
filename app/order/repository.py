"""DynamoDB access for the Orders table.

Keys: PK ``customer_id``, SK ``order_id``.
LSIs: ``order-date-index`` (customer_id + order_date) and
``order-status-index`` (customer_id + order_status) for fast order history.
GSI: ``order-id-index`` to find any order by id (admin).
"""

from boto3.dynamodb.conditions import Key

from app.core.config import get_settings
from app.core.database import get_table, serialize_item, serialize_values

ORDER_DATE_INDEX = "order-date-index"
ORDER_STATUS_INDEX = "order-status-index"
ORDER_ID_INDEX = "order-id-index"


def get_orders_table():
    """Return the Orders table resource.

    Returns:
        Table: The boto3 Table object.
    """
    return get_table(get_settings().orders_table)


def find_order(customer_id: str, order_id: str) -> dict | None:
    """Read one order of a customer.

    Args:
        customer_id: The Okta user id.
        order_id: The order id.

    Returns:
        dict | None: The order, or None if not found.
    """
    response = get_orders_table().get_item(Key={"customer_id": customer_id, "order_id": order_id})
    return response.get("Item")


def find_order_by_id(order_id: str) -> dict | None:
    """Find any order by id using the order-id GSI.

    Args:
        order_id: The order id.

    Returns:
        dict | None: The order, or None if not found.
    """
    response = get_orders_table().query(
        IndexName=ORDER_ID_INDEX,
        KeyConditionExpression=Key("order_id").eq(order_id),
        Limit=1,
    )
    items = response.get("Items", [])
    if items:
        return items[0]
    return None


def query_orders_by_date(
    customer_id: str,
    limit: int,
    start_key: dict | None,
    newest_first: bool = True,
) -> tuple[list[dict], dict | None]:
    """Read a customer's orders sorted by order date (LSI).

    Args:
        customer_id: The Okta user id.
        limit: Max number of orders.
        start_key: Where the previous page stopped.
        newest_first: Sort newest orders first.

    Returns:
        tuple: The orders and the key for the next page.
    """
    request = {
        "IndexName": ORDER_DATE_INDEX,
        "KeyConditionExpression": Key("customer_id").eq(customer_id),
        "ScanIndexForward": not newest_first,
        "Limit": limit,
    }
    if start_key:
        request["ExclusiveStartKey"] = start_key
    response = get_orders_table().query(**request)
    return response.get("Items", []), response.get("LastEvaluatedKey")


def query_orders_by_status(
    customer_id: str,
    order_status: str,
    limit: int,
    start_key: dict | None,
) -> tuple[list[dict], dict | None]:
    """Read a customer's orders that have one status (LSI).

    Args:
        customer_id: The Okta user id.
        order_status: The status to match.
        limit: Max number of orders.
        start_key: Where the previous page stopped.

    Returns:
        tuple: The orders and the key for the next page.
    """
    request = {
        "IndexName": ORDER_STATUS_INDEX,
        "KeyConditionExpression": Key("customer_id").eq(customer_id) & Key("order_status").eq(order_status),
        "Limit": limit,
    }
    if start_key:
        request["ExclusiveStartKey"] = start_key
    response = get_orders_table().query(**request)
    return response.get("Items", []), response.get("LastEvaluatedKey")


def build_put_order_action(order: dict) -> dict:
    """Build a transaction action that creates a new order.

    Args:
        order: The full order record.

    Returns:
        dict: A TransactWriteItems ``Put`` action.
    """
    return {
        "Put": {
            "TableName": get_settings().orders_table,
            "Item": serialize_item(order),
            "ConditionExpression": "attribute_not_exists(order_id)",
        }
    }


def build_status_change_action(
    customer_id: str,
    order_id: str,
    new_status: str,
    allowed_current_statuses: list[str],
    updated_at: str,
    extra_fields: dict | None = None,
) -> dict:
    """Build a transaction action that changes the order status safely.

    The change only happens if the order is still in one of the allowed
    statuses, so two requests cannot both cancel or ship the same order.

    Args:
        customer_id: The Okta user id.
        order_id: The order id.
        new_status: The status to set.
        allowed_current_statuses: Statuses the order may have now.
        updated_at: Timestamp of the change.
        extra_fields: Other attributes to set, for example the shipment id.

    Returns:
        dict: A TransactWriteItems ``Update`` action.
    """
    values = {":new_status": new_status, ":updated_at": updated_at}
    update_expression = "SET order_status = :new_status, updated_at = :updated_at"
    names = {}
    if extra_fields:
        position = 0
        for field_name, field_value in extra_fields.items():
            names[f"#extra{position}"] = field_name
            values[f":extra{position}"] = field_value
            update_expression += f", #extra{position} = :extra{position}"
            position += 1

    placeholders = []
    for position, status in enumerate(allowed_current_statuses):
        placeholder = f":allowed{position}"
        values[placeholder] = status
        placeholders.append(placeholder)

    action = {
        "TableName": get_settings().orders_table,
        "Key": serialize_values({"customer_id": customer_id, "order_id": order_id}),
        "UpdateExpression": update_expression,
        "ConditionExpression": f"order_status IN ({', '.join(placeholders)})",
        "ExpressionAttributeValues": serialize_values(values),
    }
    if names:
        action["ExpressionAttributeNames"] = names
    return {"Update": action}
