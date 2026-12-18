"""DynamoDB access for the Inventory table (PK: sku, GSI: product-index).

Stock changes use conditional writes, so stock can never go below zero
even when many customers check out at the same time.
"""

from boto3.dynamodb.conditions import Attr, Key
from botocore.exceptions import ClientError

from app.core.config import get_settings
from app.core.database import get_dynamodb_resource, get_table, serialize_item, serialize_values
from app.core.exceptions import NotFoundError

PRODUCT_INDEX = "product-index"


def get_inventory_table():
    """Return the Inventory table resource.

    Returns:
        Table: The boto3 Table object.
    """
    return get_table(get_settings().inventory_table)


def find_stock(sku: str) -> dict | None:
    """Read the stock record of one SKU.

    Args:
        sku: The SKU.

    Returns:
        dict | None: The stock record, or None if not found.
    """
    response = get_inventory_table().get_item(Key={"sku": sku}, ConsistentRead=True)
    return response.get("Item")


def find_stock_for_product(product_id: str) -> list[dict]:
    """Read the stock records of every variant of a product.

    Args:
        product_id: The product id.

    Returns:
        list[dict]: Stock records for the product's SKUs.
    """
    response = get_inventory_table().query(
        IndexName=PRODUCT_INDEX,
        KeyConditionExpression=Key("product_id").eq(product_id),
    )
    return response.get("Items", [])


def batch_find_stock(skus: list[str]) -> dict[str, dict]:
    """Read many stock records at once with strongly consistent reads.

    Args:
        skus: SKUs to read (duplicates are fine).

    Returns:
        dict[str, dict]: Stock records keyed by SKU. Missing SKUs are left out.
    """
    table_name = get_settings().inventory_table
    unique_skus = list(dict.fromkeys(skus))
    found = {}
    for start in range(0, len(unique_skus), 100):
        keys = []
        for sku in unique_skus[start:start + 100]:
            keys.append({"sku": sku})
        request = {table_name: {"Keys": keys, "ConsistentRead": True}}
        while request:
            response = get_dynamodb_resource().batch_get_item(RequestItems=request)
            for item in response["Responses"].get(table_name, []):
                found[item["sku"]] = item
            request = response.get("UnprocessedKeys") or None
    return found


def add_stock(sku: str, quantity: int, updated_at: str) -> dict:
    """Atomically add units to a SKU.

    Args:
        sku: The SKU.
        quantity: Units to add.
        updated_at: Timestamp of the change.

    Returns:
        dict: The stock record after the change.

    Raises:
        NotFoundError: If the SKU has no stock record.
    """
    try:
        response = get_inventory_table().update_item(
            Key={"sku": sku},
            UpdateExpression="ADD quantity_available :quantity SET updated_at = :updated_at",
            ConditionExpression=Attr("sku").exists(),
            ExpressionAttributeValues={":quantity": quantity, ":updated_at": updated_at},
            ReturnValues="ALL_NEW",
        )
    except ClientError as error:
        if error.response["Error"]["Code"] == "ConditionalCheckFailedException":
            raise NotFoundError(f"SKU {sku} was not found.") from error
        raise
    return response["Attributes"]


def set_stock(sku: str, quantity: int, updated_at: str) -> dict:
    """Set the exact stock of a SKU.

    Args:
        sku: The SKU.
        quantity: The new stock level.
        updated_at: Timestamp of the change.

    Returns:
        dict: The stock record after the change.

    Raises:
        NotFoundError: If the SKU has no stock record.
    """
    try:
        response = get_inventory_table().update_item(
            Key={"sku": sku},
            UpdateExpression="SET quantity_available = :quantity, updated_at = :updated_at",
            ConditionExpression=Attr("sku").exists(),
            ExpressionAttributeValues={":quantity": quantity, ":updated_at": updated_at},
            ReturnValues="ALL_NEW",
        )
    except ClientError as error:
        if error.response["Error"]["Code"] == "ConditionalCheckFailedException":
            raise NotFoundError(f"SKU {sku} was not found.") from error
        raise
    return response["Attributes"]


def build_create_stock_action(item: dict) -> dict:
    """Build a transaction action that creates a new stock record.

    Args:
        item: The stock record (sku, product_id, quantity_available, updated_at).

    Returns:
        dict: A TransactWriteItems ``Put`` action that fails if the SKU exists.
    """
    return {
        "Put": {
            "TableName": get_settings().inventory_table,
            "Item": serialize_item(item),
            "ConditionExpression": "attribute_not_exists(sku)",
        }
    }


def build_deduct_stock_action(sku: str, quantity: int, updated_at: str) -> dict:
    """Build a transaction action that removes stock only if enough is left.

    Args:
        sku: The SKU.
        quantity: Units to remove.
        updated_at: Timestamp of the change.

    Returns:
        dict: A TransactWriteItems ``Update`` action.
    """
    return {
        "Update": {
            "TableName": get_settings().inventory_table,
            "Key": serialize_values({"sku": sku}),
            "UpdateExpression": "SET quantity_available = quantity_available - :quantity, updated_at = :updated_at",
            "ConditionExpression": "attribute_exists(sku) AND quantity_available >= :quantity",
            "ExpressionAttributeValues": serialize_values({":quantity": quantity, ":updated_at": updated_at}),
        }
    }


def build_return_stock_action(sku: str, quantity: int, updated_at: str) -> dict:
    """Build a transaction action that puts stock back (for cancelled orders).

    Args:
        sku: The SKU.
        quantity: Units to add back.
        updated_at: Timestamp of the change.

    Returns:
        dict: A TransactWriteItems ``Update`` action.
    """
    return {
        "Update": {
            "TableName": get_settings().inventory_table,
            "Key": serialize_values({"sku": sku}),
            "UpdateExpression": "ADD quantity_available :quantity SET updated_at = :updated_at",
            "ExpressionAttributeValues": serialize_values({":quantity": quantity, ":updated_at": updated_at}),
        }
    }


def build_delete_stock_action(sku: str) -> dict:
    """Build a transaction action that deletes a stock record.

    Args:
        sku: The SKU.

    Returns:
        dict: A TransactWriteItems ``Delete`` action.
    """
    return {
        "Delete": {
            "TableName": get_settings().inventory_table,
            "Key": serialize_values({"sku": sku}),
        }
    }
