"""DynamoDB access for the Customers table (PK: customer_id = Okta user id, GSI: email-index)."""

from boto3.dynamodb.conditions import Attr, Key
from botocore.exceptions import ClientError

from app.core.config import get_settings
from app.core.database import build_update_expression, get_table, to_decimal
from app.core.exceptions import ConflictError, NotFoundError

EMAIL_INDEX = "email-index"


def get_customers_table():
    """Return the Customers table resource.

    Returns:
        Table: The boto3 Table object.
    """
    return get_table(get_settings().customers_table)


def insert_customer(item: dict) -> dict:
    """Save a new customer profile, failing if it already exists.

    Args:
        item: The full customer record.

    Returns:
        dict: The saved record.

    Raises:
        ConflictError: If the customer already has a profile.
    """
    try:
        get_customers_table().put_item(
            Item=to_decimal(item),
            ConditionExpression=Attr("customer_id").not_exists(),
        )
    except ClientError as error:
        if error.response["Error"]["Code"] == "ConditionalCheckFailedException":
            raise ConflictError("A profile already exists for this customer.") from error
        raise
    return item


def find_customer_by_id(customer_id: str) -> dict | None:
    """Read one customer profile.

    Args:
        customer_id: The Okta user id.

    Returns:
        dict | None: The profile, or None if not found.
    """
    response = get_customers_table().get_item(Key={"customer_id": customer_id})
    return response.get("Item")


def find_customer_by_email(email: str) -> dict | None:
    """Find a customer profile by email using the email GSI.

    Args:
        email: The email address (lower case).

    Returns:
        dict | None: The profile, or None if not found.
    """
    response = get_customers_table().query(
        IndexName=EMAIL_INDEX,
        KeyConditionExpression=Key("email").eq(email),
        Limit=1,
    )
    items = response.get("Items", [])
    if items:
        return items[0]
    return None


def update_customer_fields(customer_id: str, fields: dict, expected_updated_at: str | None = None) -> dict:
    """Update some fields of a customer profile.

    Args:
        customer_id: The Okta user id.
        fields: Attribute names and new values.
        expected_updated_at: When set, only update if the profile was not
            changed since it was read (protects the address list).

    Returns:
        dict: The profile after the update.

    Raises:
        NotFoundError: If the profile does not exist.
        ConflictError: If the profile changed since it was read.
    """
    condition = Attr("customer_id").exists()
    if expected_updated_at:
        condition = condition & Attr("updated_at").eq(expected_updated_at)

    try:
        response = get_customers_table().update_item(
            Key={"customer_id": customer_id},
            ConditionExpression=condition,
            ReturnValues="ALL_NEW",
            **build_update_expression(fields),
        )
    except ClientError as error:
        if error.response["Error"]["Code"] == "ConditionalCheckFailedException":
            if expected_updated_at:
                raise ConflictError("Your profile was changed by another request. Please try again.") from error
            raise NotFoundError("Customer profile was not found.") from error
        raise
    return response["Attributes"]
