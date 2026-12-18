"""MCP resources: read-only store data that a client can attach as context."""

from fastmcp import FastMCP
from mcp.shared.exceptions import MCPError
from mcp_types import INVALID_PARAMS

from app.category import service as category_service
from app.core.exceptions import NotFoundError
from app.mcp.tools.common import get_mcp_customer
from app.order import service as order_service
from app.product import service as product_service
from app.store_config import service as store_config_service


def read_store_rules() -> str:
    """Currency, shipping fees, delivery days and cart limit.

    Returns:
        str: The store rules as JSON.
    """
    return store_config_service.get_store_rules().model_dump_json()


def read_categories() -> str:
    """All fashion categories.

    Returns:
        str: The categories as JSON.
    """
    return category_service.list_categories(limit=100).model_dump_json()


def read_product(product_id: str) -> str:
    """One product with its sizes, colors and SKUs.

    Args:
        product_id: The product id.

    Returns:
        str: The product as JSON.

    Raises:
        MCPError: If the product does not exist.
    """
    try:
        return product_service.get_product(product_id).model_dump_json()
    except NotFoundError as error:
        raise MCPError(INVALID_PARAMS, error.message) from error


def read_my_order(order_id: str) -> str:
    """One of the logged in customer's orders. Needs login.

    Args:
        order_id: The order id.

    Returns:
        str: The order as JSON.

    Raises:
        MCPError: If the customer has no such order.
    """
    customer = get_mcp_customer()
    try:
        return order_service.get_order(customer.customer_id, order_id).model_dump_json()
    except NotFoundError as error:
        raise MCPError(INVALID_PARAMS, error.message) from error


def register_resources(mcp: FastMCP) -> None:
    """Register every store resource on the MCP server.

    Args:
        mcp: The FastMCP server.
    """
    mcp.resource("store://rules", mime_type="application/json")(read_store_rules)
    mcp.resource("store://categories", mime_type="application/json")(read_categories)
    mcp.resource("store://products/{product_id}", mime_type="application/json")(read_product)
    mcp.resource("store://orders/{order_id}", mime_type="application/json")(read_my_order)
