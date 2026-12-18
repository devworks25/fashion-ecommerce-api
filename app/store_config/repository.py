"""DynamoDB access for the StoreConfig table (PK: config_id). The store rules live in one item."""

from boto3.dynamodb.conditions import Attr
from botocore.exceptions import ClientError

from app.core.config import get_settings
from app.core.database import get_table, to_decimal
from app.core.exceptions import ConflictError

STORE_RULES_ID = "store_rules"


def get_store_config_table():
    """Return the StoreConfig table resource.

    Returns:
        Table: The boto3 Table object.
    """
    return get_table(get_settings().store_config_table)


def find_store_rules() -> dict | None:
    """Read the store rules item with a strongly consistent read.

    Returns:
        dict | None: The saved rules, or None if none were saved yet.
    """
    response = get_store_config_table().get_item(Key={"config_id": STORE_RULES_ID}, ConsistentRead=True)
    return response.get("Item")


def save_store_rules(item: dict, current_version: int) -> dict:
    """Save the store rules, only if nobody changed them since they were read.

    Args:
        item: The full rules item, including the new version.
        current_version: The version that was read (0 when nothing was saved yet).

    Returns:
        dict: The saved item.

    Raises:
        ConflictError: If the rules were changed by another request.
    """
    item = dict(item)
    item["config_id"] = STORE_RULES_ID
    if current_version == 0:
        condition = Attr("config_id").not_exists()
    else:
        condition = Attr("version").eq(current_version)

    try:
        get_store_config_table().put_item(Item=to_decimal(item), ConditionExpression=condition)
    except ClientError as error:
        if error.response["Error"]["Code"] == "ConditionalCheckFailedException":
            raise ConflictError("Store rules were changed by someone else. Read them again and retry.") from error
        raise
    return item
