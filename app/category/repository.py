"""DynamoDB access for the Categories table (PK: category_id, GSI: slug-index)."""

from boto3.dynamodb.conditions import Attr, Key
from botocore.exceptions import ClientError

from app.core.config import get_settings
from app.core.database import build_update_expression, get_table, to_decimal
from app.core.exceptions import ConflictError, NotFoundError

SLUG_INDEX = "slug-index"


def get_categories_table():
    """Return the Categories table resource.

    Returns:
        Table: The boto3 Table object.
    """
    return get_table(get_settings().categories_table)


def insert_category(item: dict) -> dict:
    """Save a new category, failing if the id already exists.

    Args:
        item: The full category record.

    Returns:
        dict: The saved record.

    Raises:
        ConflictError: If a category with the same id exists.
    """
    try:
        get_categories_table().put_item(
            Item=to_decimal(item),
            ConditionExpression=Attr("category_id").not_exists(),
        )
    except ClientError as error:
        if error.response["Error"]["Code"] == "ConditionalCheckFailedException":
            raise ConflictError("Category already exists.") from error
        raise
    return item


def find_category_by_id(category_id: str) -> dict | None:
    """Read one category by its id.

    Args:
        category_id: The category id.

    Returns:
        dict | None: The category, or None if not found.
    """
    response = get_categories_table().get_item(Key={"category_id": category_id})
    return response.get("Item")


def find_category_by_slug(slug: str) -> dict | None:
    """Find a category by its slug using the slug GSI.

    Args:
        slug: The URL friendly category name.

    Returns:
        dict | None: The category, or None if not found.
    """
    response = get_categories_table().query(
        IndexName=SLUG_INDEX,
        KeyConditionExpression=Key("slug").eq(slug),
        Limit=1,
    )
    items = response.get("Items", [])
    if items:
        return items[0]
    return None


def scan_categories(limit: int, start_key: dict | None = None) -> tuple[list[dict], dict | None]:
    """Read a page of categories.

    Args:
        limit: Max number of categories to return.
        start_key: Where the previous page stopped.

    Returns:
        tuple: The categories and the key for the next page.
    """
    scan_arguments = {"Limit": limit}
    if start_key:
        scan_arguments["ExclusiveStartKey"] = start_key
    response = get_categories_table().scan(**scan_arguments)
    return response.get("Items", []), response.get("LastEvaluatedKey")


def update_category_fields(category_id: str, fields: dict) -> dict:
    """Update some fields of an existing category.

    Args:
        category_id: The category id.
        fields: Attribute names and new values.

    Returns:
        dict: The category after the update.

    Raises:
        NotFoundError: If the category does not exist.
    """
    try:
        response = get_categories_table().update_item(
            Key={"category_id": category_id},
            ConditionExpression=Attr("category_id").exists(),
            ReturnValues="ALL_NEW",
            **build_update_expression(fields),
        )
    except ClientError as error:
        if error.response["Error"]["Code"] == "ConditionalCheckFailedException":
            raise NotFoundError(f"Category {category_id} was not found.") from error
        raise
    return response["Attributes"]


def remove_category(category_id: str) -> None:
    """Delete a category.

    Args:
        category_id: The category id.

    Raises:
        NotFoundError: If the category does not exist.
    """
    try:
        get_categories_table().delete_item(
            Key={"category_id": category_id},
            ConditionExpression=Attr("category_id").exists(),
        )
    except ClientError as error:
        if error.response["Error"]["Code"] == "ConditionalCheckFailedException":
            raise NotFoundError(f"Category {category_id} was not found.") from error
        raise
