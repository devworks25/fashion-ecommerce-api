"""Cart tools for the MCP server."""

from typing import Annotated

from fastmcp import FastMCP
from pydantic import Field

from app.cart import service as cart_service
from app.cart.schemas import CartItemAdd, CartResponse
from app.mcp.tools.common import get_mcp_customer, register_tool_group

# Same limit as the REST schema.
CartQuantity = Annotated[int, Field(ge=1, le=10)]


def view_cart() -> CartResponse:
    """Show the logged in customer's cart with prices and totals.

    Returns:
        CartResponse: The cart.
    """
    return cart_service.get_cart(get_mcp_customer().customer_id)


def add_to_cart(product_id: str, sku: str, quantity: CartQuantity = 1) -> CartResponse:
    """Add a size/color variant of a product to the cart.

    Args:
        product_id: The product id.
        sku: SKU of the chosen size and color.
        quantity: Units to add (1-10).

    Returns:
        CartResponse: The updated cart.
    """
    data = CartItemAdd(product_id=product_id, sku=sku, quantity=quantity)
    return cart_service.add_item(get_mcp_customer().customer_id, data)


def update_cart_item(sku: str, quantity: CartQuantity) -> CartResponse:
    """Change the quantity of an item already in the cart.

    Args:
        sku: SKU of the cart line.
        quantity: The new quantity (1-10).

    Returns:
        CartResponse: The updated cart.
    """
    return cart_service.update_item_quantity(get_mcp_customer().customer_id, sku, quantity)


def remove_from_cart(sku: str) -> CartResponse:
    """Remove an item from the cart.

    Args:
        sku: SKU of the cart line.

    Returns:
        CartResponse: The updated cart.
    """
    return cart_service.remove_item(get_mcp_customer().customer_id, sku)


def register(mcp: FastMCP) -> None:
    """Register the cart tools.

    Args:
        mcp: The FastMCP server.
    """
    register_tool_group(
        mcp,
        read_tools=[view_cart],
        add_tools=[add_to_cart],
        change_tools=[update_cart_item, remove_from_cart],
    )
