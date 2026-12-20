"""Shared pieces of the MCP tools: login checks, annotations and limits.

Customer tools read the Okta access token from the MCP request's
``Authorization: Bearer <token>`` header, or from ``MCP_ACCESS_TOKEN`` when
the server runs over stdio, and need the customer scope. Admin tools need
the admin scope and the admin Okta group.
"""

from typing import Annotated

import mcp_types
from fastmcp import Context, FastMCP
from fastmcp.exceptions import ToolError
from fastmcp.server.dependencies import get_http_headers, get_http_request
from mcp_types.version import MODERN_PROTOCOL_VERSIONS
from pydantic import Field

from app.auth.schemas import CurrentCustomer
from app.auth.service import authenticate_token, ensure_admin_access, ensure_customer_access
from app.core.config import get_settings
from app.core.exceptions import AuthenticationError, PermissionDeniedError

READ_ONLY = {"readOnlyHint": True, "openWorldHint": False}
ADDS_DATA = {"readOnlyHint": False, "destructiveHint": False, "openWorldHint": False}
CHANGES_DATA = {"readOnlyHint": False, "destructiveHint": True, "openWorldHint": False}

# Same limit as the REST order and product routes.
PageLimit = Annotated[int, Field(ge=1, le=100)]

CONFIRM_KEY = "confirm"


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

    Raises:
        ToolError: If the caller is not logged in or lacks the scope.
    """
    try:
        return ensure_customer_access(get_mcp_identity())
    except (AuthenticationError, PermissionDeniedError) as error:
        raise ToolError(error.message) from error


def get_mcp_admin() -> CurrentCustomer:
    """Verify the MCP caller has the admin scope and is in the admin group.

    Returns:
        CurrentCustomer: The admin.

    Raises:
        ToolError: If the caller is not logged in or is not an admin.
    """
    try:
        return ensure_admin_access(get_mcp_identity())
    except (AuthenticationError, PermissionDeniedError) as error:
        raise ToolError(error.message) from error


def client_can_confirm(ctx: Context) -> bool:
    """Check whether the MCP client can show the user a question (elicitation).

    Args:
        ctx: The MCP context of the tool call.

    Returns:
        bool: True when the client declared the elicitation capability.
    """
    try:
        capabilities = ctx.session.client_capabilities
    except RuntimeError:
        return False
    if capabilities is None:
        return False
    return capabilities.elicitation is not None


def uses_new_protocol(ctx: Context) -> bool:
    """Check whether the call came over MCP 2026-07-28 or later.

    Newer connections ask the user by returning an InputRequiredResult.
    Older ones ask with a server request (ctx.elicit).

    Args:
        ctx: The MCP context of the tool call.

    Returns:
        bool: True on the newer protocol.
    """
    request_context = ctx.request_context
    if request_context is None:
        return False
    return request_context.protocol_version in MODERN_PROTOCOL_VERSIONS


def build_question(message: str, state: str | None = None) -> mcp_types.InputRequiredResult:
    """Build a yes/no question for the client to show the user.

    Args:
        message: The question to show.
        state: Value to get back with the answer, as ``ctx.request_state``. The
            server seals it, so the client cannot change it.

    Returns:
        InputRequiredResult: The question. The client asks the user and calls
        the tool again with the answer.
    """
    schema = {
        "type": "object",
        "properties": {"value": {"type": "boolean", "title": "Confirm"}},
        "required": ["value"],
    }
    params = mcp_types.ElicitRequestFormParams(message=message, requested_schema=schema)
    question = mcp_types.ElicitRequest(params=params)
    return mcp_types.InputRequiredResult(input_requests={CONFIRM_KEY: question}, request_state=state)


def read_user_answer(ctx: Context) -> bool | None:
    """Read the user's answer to the question from build_question.

    Args:
        ctx: The MCP context of the tool call.

    Returns:
        bool | None: None if the question was not asked yet, True if the user
        said yes, False if they said no or closed the question.
    """
    answers = ctx.input_responses
    if not answers or CONFIRM_KEY not in answers:
        return None
    answer = answers[CONFIRM_KEY]
    if getattr(answer, "action", None) != "accept":
        return False
    content = answer.content or {}
    return content.get("value") is True


async def confirm_with_user(
    ctx: Context, message: str, state: str | None = None
) -> bool | mcp_types.InputRequiredResult:
    """Ask the user a yes/no question through their MCP client.

    The question goes to the user, not the model, so the model cannot answer it.

    Args:
        ctx: The MCP context of the tool call.
        message: The question to show.
        state: Sent with the question on the newer protocol, see build_question.

    Returns:
        bool | InputRequiredResult: The user's answer. On the newer protocol
        the first call gives an InputRequiredResult, which the tool must return.
    """
    if uses_new_protocol(ctx):
        answer = read_user_answer(ctx)
        if answer is None:
            return build_question(message, state)
        return answer
    result = await ctx.elicit(message, response_type=bool, response_title="Confirm")
    return result.action == "accept" and result.data is True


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
