"""DynamoDB access for the Cart table (PK: customer_id, SK: sku). One row per cart line."""

from boto3.dynamodb.conditions import Attr, Key
from botocore.exceptions import ClientError

from app.core.config import get_settings
from app.core.database import get_table, serialize_values, to_decimal
from app.core.exceptions import ConflictError, NotFoundError


def get_cart_table():
    """Return the Cart table resource.

    Returns:
        Table: The boto3 Table object.
    """
    return get_table(get_settings().cart_table)


def find_cart_items(customer_id: str) -> list[dict]:
    """Read every line in a customer's cart.

    Args:
        customer_id: The Okta user id.

    Returns:
        list[dict]: The cart lines.
    """
    table = get_cart_table()
    request = {"KeyConditionExpression": Key("customer_id").eq(customer_id), "ConsistentRead": True}
    items = []
    while True:
        response = table.query(**request)
        items.extend(response.get("Items", []))
        last_key = response.get("LastEvaluatedKey")
        if not last_key:
            break
        request["ExclusiveStartKey"] = last_key
    return items


def find_cart_item(customer_id: str, sku: str) -> dict | None:
    """Read one cart line.

    Args:
        customer_id: The Okta user id.
        sku: The SKU of the line.

    Returns:
        dict | None: The cart line, or None if it is not in the cart.
    """
    response = get_cart_table().get_item(Key={"customer_id": customer_id, "sku": sku}, ConsistentRead=True)
    return response.get("Item")


def save_cart_item(item: dict) -> dict:
    """Create a cart line only if it is still absent.

    Args:
        item: The full cart line.

    Returns:
        dict: The saved line.
    """
    try:
        get_cart_table().put_item(Item=to_decimal(item), ConditionExpression=Attr("sku").not_exists())
    except ClientError as error:
        if error.response["Error"]["Code"] == "ConditionalCheckFailedException":
            raise ConflictError("Cart item changed. Refresh your cart and try again.") from error
        raise
    return item


def update_cart_quantity(customer_id: str, sku: str, quantity: int, updated_at: str, expected_quantity: int) -> dict:
    """Change the quantity of a cart line.

    Args:
        customer_id: The Okta user id.
        sku: The SKU of the line.
        quantity: The new quantity.
        updated_at: Timestamp of the change.
        expected_quantity: Quantity read before the change.

    Returns:
        dict: The line after the update.

    Raises:
        ConflictError: If the line changed or was removed.
    """
    try:
        response = get_cart_table().update_item(
            Key={"customer_id": customer_id, "sku": sku},
            UpdateExpression="SET quantity = :quantity, updated_at = :updated_at",
            ConditionExpression=Attr("quantity").eq(expected_quantity),
            ExpressionAttributeValues={":quantity": quantity, ":updated_at": updated_at},
            ReturnValues="ALL_NEW",
        )
    except ClientError as error:
        if error.response["Error"]["Code"] == "ConditionalCheckFailedException":
            raise ConflictError("Cart item changed. Refresh your cart and try again.") from error
        raise
    return response["Attributes"]


def delete_cart_item(customer_id: str, sku: str) -> None:
    """Remove a line from the cart.

    Args:
        customer_id: The Okta user id.
        sku: The SKU of the line.

    Raises:
        NotFoundError: If the SKU is not in the cart.
    """
    try:
        get_cart_table().delete_item(
            Key={"customer_id": customer_id, "sku": sku},
            ConditionExpression=Attr("sku").exists(),
        )
    except ClientError as error:
        if error.response["Error"]["Code"] == "ConditionalCheckFailedException":
            raise NotFoundError(f"SKU {sku} is not in your cart.") from error
        raise


def delete_all_cart_items(customer_id: str) -> int:
    """Remove every line from a customer's cart.

    Args:
        customer_id: The Okta user id.

    Returns:
        int: Number of lines removed.
    """
    items = find_cart_items(customer_id)
    with get_cart_table().batch_writer() as batch:
        for item in items:
            batch.delete_item(Key={"customer_id": customer_id, "sku": item["sku"]})
    return len(items)


def build_delete_cart_item_action(customer_id: str, sku: str, expected_quantity: int) -> dict:
    """Build a transaction action that removes a cart line at checkout.

    The quantity condition makes checkout fail if the cart was changed
    by another request while the order was being placed.

    Args:
        customer_id: The Okta user id.
        sku: The SKU of the line.
        expected_quantity: The quantity that was priced for the order.

    Returns:
        dict: A TransactWriteItems ``Delete`` action.
    """
    return {
        "Delete": {
            "TableName": get_settings().cart_table,
            "Key": serialize_values({"customer_id": customer_id, "sku": sku}),
            "ConditionExpression": "quantity = :expected_quantity",
            "ExpressionAttributeValues": serialize_values({":expected_quantity": expected_quantity}),
        }
    }
