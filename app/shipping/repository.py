"""DynamoDB access for the Shipments table.

Keys: PK ``shipment_id``.
GSIs: ``order-index`` (order_id), ``tracking-index`` (tracking_number) and
``status-index`` (shipment_status + created_at) for admin work queues.
"""

from boto3.dynamodb.conditions import Key

from app.core.config import get_settings
from app.core.database import get_table, serialize_item, serialize_values

ORDER_INDEX = "order-index"
TRACKING_INDEX = "tracking-index"
STATUS_INDEX = "status-index"


def get_shipments_table():
    """Return the Shipments table resource.

    Returns:
        Table: The boto3 Table object.
    """
    return get_table(get_settings().shipments_table)


def find_shipment_by_id(shipment_id: str) -> dict | None:
    """Read one shipment.

    Args:
        shipment_id: The shipment id.

    Returns:
        dict | None: The shipment, or None if not found.
    """
    response = get_shipments_table().get_item(Key={"shipment_id": shipment_id}, ConsistentRead=True)
    return response.get("Item")


def find_first_by_index(index_name: str, key_name: str, key_value: str) -> dict | None:
    """Return the first item of a GSI query with one key value.

    Args:
        index_name: The GSI name.
        key_name: The GSI partition key name.
        key_value: The value to look for.

    Returns:
        dict | None: The first matching shipment, or None.
    """
    response = get_shipments_table().query(
        IndexName=index_name,
        KeyConditionExpression=Key(key_name).eq(key_value),
        Limit=1,
    )
    items = response.get("Items", [])
    if items:
        return items[0]
    return None


def find_shipment_by_order(order_id: str) -> dict | None:
    """Find the shipment of an order.

    Args:
        order_id: The order id.

    Returns:
        dict | None: The shipment, or None if the order has not shipped.
    """
    return find_first_by_index(ORDER_INDEX, "order_id", order_id)


def find_shipment_by_tracking_number(tracking_number: str) -> dict | None:
    """Find a shipment by carrier tracking number.

    Args:
        tracking_number: The tracking number.

    Returns:
        dict | None: The shipment, or None if not found.
    """
    return find_first_by_index(TRACKING_INDEX, "tracking_number", tracking_number)


def query_shipments_by_status(
    shipment_status: str,
    limit: int,
    start_key: dict | None,
) -> tuple[list[dict], dict | None]:
    """Read shipments with one status, oldest first (a work queue).

    Args:
        shipment_status: The status to match.
        limit: Max number of shipments.
        start_key: Where the previous page stopped.

    Returns:
        tuple: The shipments and the key for the next page.
    """
    request = {
        "IndexName": STATUS_INDEX,
        "KeyConditionExpression": Key("shipment_status").eq(shipment_status),
        "ScanIndexForward": True,
        "Limit": limit,
    }
    if start_key:
        request["ExclusiveStartKey"] = start_key
    response = get_shipments_table().query(**request)
    return response.get("Items", []), response.get("LastEvaluatedKey")


def build_put_shipment_action(shipment: dict) -> dict:
    """Build a transaction action that creates a shipment.

    Args:
        shipment: The full shipment record.

    Returns:
        dict: A TransactWriteItems ``Put`` action.
    """
    return {
        "Put": {
            "TableName": get_settings().shipments_table,
            "Item": serialize_item(shipment),
            "ConditionExpression": "attribute_not_exists(shipment_id)",
        }
    }


def build_add_event_action(
    shipment_id: str,
    event: dict,
    new_status: str,
    expected_status: str,
    updated_at: str,
    delivered_at: str | None = None,
) -> dict:
    """Build a transaction action that appends a tracking event and moves the status.

    The update only happens if the shipment still has ``expected_status``,
    so two updates cannot race each other.

    Args:
        shipment_id: The shipment id.
        event: The tracking event to append.
        new_status: The new shipment status.
        expected_status: The status the shipment must have now.
        updated_at: Timestamp of the change.
        delivered_at: Delivery time, set when the shipment is delivered.

    Returns:
        dict: A TransactWriteItems ``Update`` action.
    """
    update_expression = (
        "SET events = list_append(events, :new_events), shipment_status = :new_status, updated_at = :updated_at"
    )
    values = {
        ":new_events": [event],
        ":new_status": new_status,
        ":expected_status": expected_status,
        ":updated_at": updated_at,
    }
    if delivered_at:
        update_expression += ", delivered_at = :delivered_at"
        values[":delivered_at"] = delivered_at

    return {
        "Update": {
            "TableName": get_settings().shipments_table,
            "Key": serialize_values({"shipment_id": shipment_id}),
            "UpdateExpression": update_expression,
            "ConditionExpression": "shipment_status = :expected_status",
            "ExpressionAttributeValues": serialize_values(values),
        }
    }
