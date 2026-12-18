"""Shared pieces of the MCP tools: login checks, annotations and limits.

Customer tools read the Okta access token from the MCP request's
``Authorization: Bearer <token>`` header, or from ``MCP_ACCESS_TOKEN`` when
the server runs over stdio, and need the customer scope. Admin tools need
the admin scope and the admin Okta group.
"""

from typing import Annotated

from fastmcp import FastMCP
from fastmcp.server.dependencies import get_http_headers, get_http_request
from pydantic import Field

from app.auth.schemas import CurrentCustomer
from app.auth.service import authenticate_token, ensure_admin_access, ensure_customer_access
from app.core.config import get_settings
from app.core.exceptions import AuthenticationError

READ_ONLY = {"readOnlyHint": True, "openWorldHint": False}
ADDS_DATA = {"readOnlyHint": False, "destructiveHint": False, "openWorldHint": False}
CHANGES_DATA = {"readOnlyHint": False, "destructiveHint": True, "openWorldHint": False}

# Same limit as the REST order and product routes.
PageLimit = Annotated[int, Field(ge=1, le=100)]


def is_http_request() -> bool:
    """Check whether the current MCP call arrived over HTTP.

    Returns:
        bool: False when the server runs over stdio or in memory.
    """
    try:
        get_http_request()
    except RuntimeError:
        return False
    return True


def get_mcp_identity() -> CurrentCustomer:
    """Find and verify the Okta token for the current MCP call.

    Returns:
        CurrentCustomer: The verified identity.

    Raises:
        AuthenticationError: If no valid token was sent.
    """
    headers = get_http_headers(include={"authorization"})
    authorization = headers.get("authorization", "")
    token = None
    if authorization.lower().startswith("bearer "):
        token = authorization[7:].strip()
    # The environment token is only for stdio. Over HTTP every caller must send their own.
    if not token and not is_http_request():
        token = get_settings().mcp_access_token
    if not token:
        raise AuthenticationError("This tool needs login. Send an Okta access token as a Bearer token.")
    return authenticate_token(token)


def get_mcp_customer() -> CurrentCustomer:
    """Verify the MCP caller has the customer scope.

    Returns:
        CurrentCustomer: The logged in customer.
    """
    return ensure_customer_access(get_mcp_identity())


def get_mcp_admin() -> CurrentCustomer:
    """Verify the MCP caller has the admin scope and is in the admin group.

    Returns:
        CurrentCustomer: The admin.
    """
    return ensure_admin_access(get_mcp_identity())


def register_tool_group(
    mcp: FastMCP, read_tools: list, add_tools: list | None = None, change_tools: list | None = None
) -> None:
    """Register one domain's tools with the matching annotations.

    Args:
        mcp: The FastMCP server.
        read_tools: Functions that only read data.
        add_tools: Functions that only add new data.
        change_tools: Functions that overwrite, remove or cancel data.
    """
    groups = ((read_tools, READ_ONLY), (add_tools or [], ADDS_DATA), (change_tools or [], CHANGES_DATA))
    for tool_handlers, annotations in groups:
        for tool_handler in tool_handlers:
            title = tool_handler.__name__.replace("_", " ").capitalize()
            mcp.tool(tool_handler, title=title, annotations=annotations)
