"""Tests for the MCP server tools."""

import asyncio

from fastmcp import Client
from fastmcp.exceptions import ToolError

from app.core.config import get_settings
from app.mcp.server import mcp
from tests.conftest import ADMIN, create_sample_product, make_client_for, make_token


def run_async(coroutine):
    """Run a coroutine to completion in a new event loop.

    Args:
        coroutine: The coroutine to run.

    Returns:
        Any: The coroutine result.
    """
    return asyncio.run(coroutine)


async def list_tool_names() -> list[str]:
    """Connect to the MCP server in memory and list tool names.

    Returns:
        list[str]: Registered tool names.
    """
    async with Client(mcp) as mcp_client:
        tools = await mcp_client.list_tools()
    names = []
    for tool in tools:
        names.append(tool.name)
    return names


async def call_tool(name: str, arguments: dict):
    """Call one MCP tool in memory.

    Args:
        name: Tool name.
        arguments: Tool arguments.

    Returns:
        CallToolResult: The tool result.
    """
    async with Client(mcp) as mcp_client:
        return await mcp_client.call_tool(name, arguments)


def test_store_actions_are_exposed_as_tools():
    """Catalog, cart, order and admin actions are all available as MCP tools."""
    names = run_async(list_tool_names())
    expected_tools = [
        "search_products",
        "add_to_cart",
        "view_cart",
        "checkout",
        "cancel_my_order",
        "admin_restock",
        "admin_create_shipment",
        "track_shipment",
    ]
    for expected in expected_tools:
        assert expected in names


def test_search_products_tool_uses_product_service():
    """The search tool returns products created through the API."""
    create_sample_product(make_client_for(ADMIN))
    result = run_async(call_tool("search_products", {"search": "oxford"}))
    assert len(result.structured_content["items"]) == 1


def test_customer_tools_need_a_token():
    """Cart tools fail with a clear message when no Okta token is sent."""
    try:
        run_async(call_tool("view_cart", {}))
        raised = False
    except ToolError as error:
        raised = "login" in str(error).lower()
    assert raised


def use_mcp_token(monkeypatch, token: str) -> None:
    """Make MCP tools use this token, as when running over stdio.

    Args:
        monkeypatch: pytest monkeypatch fixture.
        token: The access token.
    """
    monkeypatch.setenv("MCP_ACCESS_TOKEN", token)
    get_settings.cache_clear()


def test_mcp_customer_tools_check_scope(monkeypatch, okta_keys):
    """MCP cart tools need fashion.customer, just like the REST routes."""
    use_mcp_token(monkeypatch, make_token(okta_keys, scp=["openid"]))
    try:
        run_async(call_tool("view_cart", {}))
        message = ""
    except ToolError as error:
        message = str(error)
    assert "fashion.customer" in message

    use_mcp_token(monkeypatch, make_token(okta_keys))
    result = run_async(call_tool("view_cart", {}))
    assert result.structured_content["items"] == []


def test_mcp_admin_tools_check_scope(monkeypatch, okta_keys):
    """MCP admin tools need fashion.admin and the admin group."""
    use_mcp_token(monkeypatch, make_token(okta_keys, groups=["FashionStoreAdmins"]))
    try:
        run_async(call_tool("admin_restock", {"sku": "ANY-SKU", "quantity": 1}))
        message = ""
    except ToolError as error:
        message = str(error)
    assert "fashion.admin" in message
