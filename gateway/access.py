"""Decide which login an MCP request needs, and check the token for it.

Token checks come from ``app.auth.service``, so the gateway, the API and MCP
share one set of auth rules.
"""

import json
from enum import IntEnum

from app.auth.service import authenticate_token, ensure_admin_access, ensure_customer_access
from app.core.exceptions import AuthenticationError

# Any tool not listed here needs a login, so a new tool is protected by default.
PUBLIC_TOOLS = [
    "list_categories",
    "list_products",
    "search_products",
    "get_product",
    "check_product_stock",
    "track_shipment",
    "get_store_rules",
]


class AccessLevel(IntEnum):
    """What a request needs, from least to most."""

    PUBLIC = 0
    CUSTOMER = 1
    ADMIN = 2


def get_message_access(message: object) -> AccessLevel:
    """Return the access one JSON-RPC message needs.

    Args:
        message: The decoded message.

    Returns:
        AccessLevel: The access needed.
    """
    if not isinstance(message, dict) or not isinstance(message.get("params"), dict):
        return AccessLevel.PUBLIC
    method = message.get("method")
    params = message["params"]
    if method == "tools/call":
        tool_name = str(params.get("name"))
        if tool_name.startswith("admin_"):
            return AccessLevel.ADMIN
        if tool_name not in PUBLIC_TOOLS:
            return AccessLevel.CUSTOMER
    if method == "resources/read" and str(params.get("uri")).startswith("store://orders/"):
        return AccessLevel.CUSTOMER
    return AccessLevel.PUBLIC


def get_request_access(body: bytes) -> AccessLevel:
    """Return the highest access an MCP request body needs.

    Args:
        body: The raw JSON-RPC request body.

    Returns:
        AccessLevel: The access needed.

    Raises:
        ValueError: If the body is not valid JSON.
    """
    payload = json.loads(body)
    messages = payload if isinstance(payload, list) else [payload]
    required = AccessLevel.PUBLIC
    for message in messages:
        required = max(required, get_message_access(message))
    return required


def check_access(authorization: str, required: AccessLevel) -> None:
    """Verify the caller's token against the access a request needs.

    A token that is sent is always verified, even for public requests.

    Args:
        authorization: The ``Authorization`` header value.
        required: The access the request needs.

    Raises:
        AuthenticationError: If a needed token is missing or not valid.
        PermissionDeniedError: If the token lacks a scope or the admin group.
    """
    if not authorization and required == AccessLevel.PUBLIC:
        return
    scheme, separator, token = authorization.partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        raise AuthenticationError("Please log in. A Bearer access token is required.")

    customer = authenticate_token(token.strip())
    if required == AccessLevel.CUSTOMER:
        ensure_customer_access(customer)
    if required == AccessLevel.ADMIN:
        ensure_admin_access(customer)
