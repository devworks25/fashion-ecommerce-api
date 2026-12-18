"""Inventory tools for the MCP server."""

from typing import Annotated

from fastmcp import FastMCP
from pydantic import Field

from app.inventory import service as inventory_service
from app.inventory.schemas import StockResponse
from app.mcp.tools.common import get_mcp_admin, register_tool_group

# Same limit as the REST schema.
RestockQuantity = Annotated[int, Field(gt=0, le=100000)]


def check_product_stock(product_id: str) -> list[StockResponse]:
    """Check how many units are in stock for every variant of a product.

    Args:
        product_id: The product id.

    Returns:
        list[StockResponse]: Stock per SKU.
    """
    return inventory_service.get_product_stock(product_id)


def admin_restock(sku: str, quantity: RestockQuantity) -> StockResponse:
    """Add units to a SKU. Admin only.

    Args:
        sku: The SKU.
        quantity: Units to add.

    Returns:
        StockResponse: The stock after restocking.
    """
    get_mcp_admin()
    return inventory_service.restock(sku, quantity)


def register(mcp: FastMCP) -> None:
    """Register the inventory tools.

    Args:
        mcp: The FastMCP server.
    """
    register_tool_group(
        mcp,
        read_tools=[check_product_stock],
        add_tools=[admin_restock],
    )
