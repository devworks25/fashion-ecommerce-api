"""MCP tools that reuse the domain services, so an AI agent can run every store action.

There is one module per domain. Public tools (catalog, stock) need no login;
see ``common.py`` for how the others are protected.
"""

from fastmcp import FastMCP

from app.mcp.tools import cart, category, customer, inventory, order, product, shipping, store_config

TOOL_MODULES = [category, product, inventory, cart, customer, order, shipping, store_config]


def register_tools(mcp: FastMCP) -> None:
    """Register every store tool on the MCP server.

    Args:
        mcp: The FastMCP server.
    """
    for tool_module in TOOL_MODULES:
        tool_module.register(mcp)
