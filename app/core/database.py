"""DynamoDB connection manager and small helpers shared by all repositories."""

import base64
import json
import uuid
from datetime import datetime, timezone
from decimal import Decimal
from functools import lru_cache
from typing import Any

import boto3
from boto3.dynamodb.types import TypeSerializer
from botocore.config import Config
from botocore.exceptions import ClientError

from app.core.config import get_settings
from app.core.exceptions import BadRequestError, ConflictError, OutOfStockError, StoreError


def build_session_kwargs() -> dict:
    """Collect the boto3 connection arguments from settings.

    Returns:
        dict: Region, optional endpoint and optional credentials.
    """
    settings = get_settings()
    kwargs = {
        "region_name": settings.aws_region,
        "config": Config(retries={"max_attempts": 5, "mode": "standard"}),
    }
    if settings.dynamodb_endpoint_url:
        kwargs["endpoint_url"] = settings.dynamodb_endpoint_url
    if settings.aws_access_key_id and settings.aws_secret_access_key:
        kwargs["aws_access_key_id"] = settings.aws_access_key_id
        kwargs["aws_secret_access_key"] = settings.aws_secret_access_key
    return kwargs


@lru_cache
def get_dynamodb_resource():
    """Create the boto3 DynamoDB resource once and reuse it.

    Returns:
        boto3.resources.base.ServiceResource: The DynamoDB resource.
    """
    return boto3.resource("dynamodb", **build_session_kwargs())


@lru_cache
def get_dynamodb_client():
    """Create the low level boto3 DynamoDB client once and reuse it.

    Returns:
        botocore.client.BaseClient: The DynamoDB client.
    """
    return boto3.client("dynamodb", **build_session_kwargs())


def get_table(table_name: str):
    """Return a DynamoDB Table object by name.

    Args:
        table_name: Full name of the table.

    Returns:
        Table: The boto3 Table resource.
    """
    return get_dynamodb_resource().Table(table_name)


def reset_connections() -> None:
    """Forget cached clients so the next call builds new ones.

    Used by tests and scripts that change settings at runtime.
    """
    get_dynamodb_resource.cache_clear()
    get_dynamodb_client.cache_clear()


def utc_now_iso() -> str:
    """Return the current UTC time as an ISO 8601 string.

    Returns:
        str: For example ``2026-12-18T10:15:30.123456+00:00``.
    """
    return datetime.now(timezone.utc).isoformat()


def generate_id() -> str:
    """Create a new random id for a record.

    Returns:
        str: A UUID4 string.
    """
    return str(uuid.uuid4())


def build_update_expression(fields: dict) -> dict:
    """Build the UpdateExpression arguments for an ``update_item`` call.

    Attribute names are always aliased, so reserved words like ``name`` or
    ``status`` are safe to use.

    Args:
        fields: Attribute names and their new values.

    Returns:
        dict: UpdateExpression, ExpressionAttributeNames and
        ExpressionAttributeValues ready to pass to boto3.
    """
    set_parts = []
    names = {}
    values = {}
    position = 0
    for field_name, field_value in fields.items():
        name_alias = f"#field{position}"
        value_alias = f":value{position}"
        set_parts.append(f"{name_alias} = {value_alias}")
        names[name_alias] = field_name
        values[value_alias] = to_decimal(field_value)
        position += 1

    return {
        "UpdateExpression": "SET " + ", ".join(set_parts),
        "ExpressionAttributeNames": names,
        "ExpressionAttributeValues": values,
    }


def to_decimal(value: Any) -> Any:
    """Convert floats (also inside lists and dicts) to Decimal for DynamoDB.

    Args:
        value: Any Python value about to be written to DynamoDB.

    Returns:
        Any: The same value with every float replaced by a Decimal.
    """
    if isinstance(value, float):
        return Decimal(str(value))
    if isinstance(value, dict):
        converted = {}
        for key, item in value.items():
            converted[key] = to_decimal(item)
        return converted
    if isinstance(value, list):
        converted_list = []
        for item in value:
            converted_list.append(to_decimal(item))
        return converted_list
    return value


def decimal_to_json_number(value: Any) -> Any:
    """Help ``json.dumps`` write Decimal values as plain numbers.

    Args:
        value: A value json cannot serialize by itself.

    Returns:
        int | float | str: An int or float for Decimals, otherwise a string.
    """
    if isinstance(value, Decimal):
        if value == value.to_integral_value():
            return int(value)
        return float(value)
    return str(value)


def encode_page_token(last_key: dict | None) -> str | None:
    """Turn a DynamoDB LastEvaluatedKey into an opaque page token.

    Args:
        last_key: The LastEvaluatedKey returned by a query or scan.

    Returns:
        str | None: A URL safe token, or None when there are no more pages.
    """
    if not last_key:
        return None
    raw = json.dumps(last_key, default=decimal_to_json_number).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("utf-8")


def decode_page_token(token: str | None) -> dict | None:
    """Turn a page token back into an ExclusiveStartKey.

    Args:
        token: The token created by ``encode_page_token``.

    Returns:
        dict | None: The start key, or None when no token was given.

    Raises:
        BadRequestError: If the token is not valid.
    """
    if not token:
        return None
    try:
        raw = base64.urlsafe_b64decode(token.encode("utf-8"))
        return to_decimal(json.loads(raw, parse_float=Decimal))
    except (ValueError, TypeError) as error:
        raise BadRequestError("Invalid page token.") from error


def serialize_item(item: dict) -> dict:
    """Convert a plain Python dict into DynamoDB attribute value format.

    Args:
        item: A dict using normal Python values.

    Returns:
        dict: The same data in low level ``{"S": ...}`` format.
    """
    serializer = TypeSerializer()
    serialized = {}
    for key, value in to_decimal(item).items():
        serialized[key] = serializer.serialize(value)
    return serialized


def serialize_values(values: dict) -> dict:
    """Serialize ExpressionAttributeValues or a Key for the low level client.

    Args:
        values: A dict of names to Python values.

    Returns:
        dict: The same dict in low level attribute value format.
    """
    return serialize_item(values)


def run_transaction(
    actions: list[dict],
    error_class: type[StoreError] = OutOfStockError,
    error_message: str = "Some items are no longer in stock. Please review your cart and try again.",
) -> None:
    """Run several writes as one all-or-nothing DynamoDB transaction.

    Args:
        actions: TransactWriteItems actions already in low level format.
        error_class: Error to raise when a condition check fails.
        error_message: Message for that error.

    Raises:
        StoreError: ``error_class`` when any condition check fails.
        BadRequestError: If the transaction has more than 100 actions.
    """
    if not actions:
        return
    if len(actions) > 100:
        raise BadRequestError("Too many items in one transaction (max 100).")
    try:
        get_dynamodb_client().transact_write_items(TransactItems=actions)
    except ClientError as error:
        if error.response["Error"]["Code"] != "TransactionCanceledException":
            raise
        reasons = error.response.get("CancellationReasons", [])
        failed_positions = []
        for position, reason in enumerate(reasons):
            if reason.get("Code") == "ConditionalCheckFailed":
                failed_positions.append(position)
        if not failed_positions:
            raise ConflictError("Another request changed the same data. Please try again.") from error
        raise error_class(error_message, details={"failed_actions": failed_positions}) from error
