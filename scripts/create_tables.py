"""Create all 8 DynamoDB tables with their keys, LSIs and GSIs.

Run with:  python -m scripts.create_tables
Safe to run more than once: tables that already exist are skipped.
"""

import logging
import time

from botocore.exceptions import BotoCoreError, ClientError

from app.core.config import get_settings
from app.core.database import get_dynamodb_client

logger = logging.getLogger(__name__)


def build_attribute(name: str, attribute_type: str = "S") -> dict:
    """Build one AttributeDefinitions entry.

    Args:
        name: Attribute name.
        attribute_type: "S" for string or "N" for number.

    Returns:
        dict: The attribute definition.
    """
    return {"AttributeName": name, "AttributeType": attribute_type}


def build_key_schema(partition_key: str, sort_key: str | None = None) -> list[dict]:
    """Build a KeySchema list for a table or index.

    Args:
        partition_key: Name of the HASH key.
        sort_key: Optional name of the RANGE key.

    Returns:
        list[dict]: The key schema.
    """
    schema = [{"AttributeName": partition_key, "KeyType": "HASH"}]
    if sort_key:
        schema.append({"AttributeName": sort_key, "KeyType": "RANGE"})
    return schema


def build_index(index_name: str, partition_key: str, sort_key: str | None = None) -> dict:
    """Build a secondary index definition that projects all attributes.

    Args:
        index_name: Name of the index.
        partition_key: HASH key of the index.
        sort_key: Optional RANGE key of the index.

    Returns:
        dict: The index definition.
    """
    return {
        "IndexName": index_name,
        "KeySchema": build_key_schema(partition_key, sort_key),
        "Projection": {"ProjectionType": "ALL"},
    }


def build_table_definitions() -> list[dict]:
    """Describe every table used by the store.

    Returns:
        list[dict]: Keyword arguments for ``create_table``, one per table.
    """
    settings = get_settings()
    return [
        {
            "TableName": settings.categories_table,
            "AttributeDefinitions": [build_attribute("category_id"), build_attribute("slug")],
            "KeySchema": build_key_schema("category_id"),
            "GlobalSecondaryIndexes": [build_index("slug-index", "slug")],
        },
        {
            "TableName": settings.products_table,
            "AttributeDefinitions": [
                build_attribute("product_id"),
                build_attribute("category_id"),
                build_attribute("price", "N"),
                build_attribute("created_at"),
            ],
            "KeySchema": build_key_schema("product_id"),
            "GlobalSecondaryIndexes": [
                build_index("category-price-index", "category_id", "price"),
                build_index("category-created-index", "category_id", "created_at"),
            ],
        },
        {
            "TableName": settings.customers_table,
            "AttributeDefinitions": [build_attribute("customer_id"), build_attribute("email")],
            "KeySchema": build_key_schema("customer_id"),
            "GlobalSecondaryIndexes": [build_index("email-index", "email")],
        },
        {
            "TableName": settings.cart_table,
            "AttributeDefinitions": [build_attribute("customer_id"), build_attribute("sku")],
            "KeySchema": build_key_schema("customer_id", "sku"),
        },
        {
            "TableName": settings.orders_table,
            "AttributeDefinitions": [
                build_attribute("customer_id"),
                build_attribute("order_id"),
                build_attribute("order_date"),
                build_attribute("order_status"),
            ],
            "KeySchema": build_key_schema("customer_id", "order_id"),
            "LocalSecondaryIndexes": [
                build_index("order-date-index", "customer_id", "order_date"),
                build_index("order-status-index", "customer_id", "order_status"),
            ],
            "GlobalSecondaryIndexes": [build_index("order-id-index", "order_id")],
        },
        {
            "TableName": settings.inventory_table,
            "AttributeDefinitions": [build_attribute("sku"), build_attribute("product_id")],
            "KeySchema": build_key_schema("sku"),
            "GlobalSecondaryIndexes": [build_index("product-index", "product_id")],
        },
        {
            "TableName": settings.shipments_table,
            "AttributeDefinitions": [
                build_attribute("shipment_id"),
                build_attribute("order_id"),
                build_attribute("tracking_number"),
                build_attribute("shipment_status"),
                build_attribute("created_at"),
            ],
            "KeySchema": build_key_schema("shipment_id"),
            "GlobalSecondaryIndexes": [
                build_index("order-index", "order_id"),
                build_index("tracking-index", "tracking_number"),
                build_index("status-index", "shipment_status", "created_at"),
            ],
        },
        {
            "TableName": settings.store_config_table,
            "AttributeDefinitions": [build_attribute("config_id")],
            "KeySchema": build_key_schema("config_id"),
        },
    ]


def create_tables() -> list[str]:
    """Create every missing table and wait until each one is active.

    Returns:
        list[str]: Names of the tables that were created in this run.
    """
    client = get_dynamodb_client()
    existing_tables = client.list_tables()["TableNames"]
    created = []

    for definition in build_table_definitions():
        table_name = definition["TableName"]
        if table_name in existing_tables:
            logger.info("Table %s already exists, skipping.", table_name)
            continue

        try:
            client.create_table(BillingMode="PAY_PER_REQUEST", **definition)
        except ClientError as error:
            if error.response["Error"]["Code"] == "ResourceInUseException":
                logger.info("Table %s is already being created.", table_name)
                continue
            raise

        client.get_waiter("table_exists").wait(TableName=table_name)
        created.append(table_name)
        logger.info("Created table %s", table_name)

    return created


def wait_for_dynamodb(attempts: int = 30, delay_seconds: float = 2.0) -> None:
    """Wait until DynamoDB answers, useful when DynamoDB Local is still starting.

    Args:
        attempts: How many times to try.
        delay_seconds: Pause between tries.

    Raises:
        RuntimeError: If DynamoDB never answers.
    """
    for attempt in range(1, attempts + 1):
        try:
            get_dynamodb_client().list_tables(Limit=1)
            return
        except (BotoCoreError, ClientError) as error:
            logger.info("Waiting for DynamoDB (%s/%s): %s", attempt, attempts, error)
            time.sleep(delay_seconds)
    raise RuntimeError("DynamoDB is not reachable. Check DYNAMODB_ENDPOINT_URL and AWS settings.")


def main() -> None:
    """Entry point for the command line."""
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    wait_for_dynamodb()
    created = create_tables()
    logger.info("Done. %s new table(s) created.", len(created))


if __name__ == "__main__":
    main()
