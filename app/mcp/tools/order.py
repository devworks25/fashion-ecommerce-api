"""Order tools for the MCP server."""

from fastmcp import FastMCP
from fastmcp.exceptions import ToolError

from app.mcp.tools.common import PageLimit, get_mcp_admin, get_mcp_customer, register_tool_group
from app.order import service as order_service
from app.order.schemas import CheckoutRequest, OrderListResponse, OrderResponse, OrderStatus
from app.shipping.schemas import ShippingMethod

def list_my_orders(status: OrderStatus | None = None, limit: PageLimit = 20) -> OrderListResponse:
    """List the logged in customer's orders, newest first.

    Args:
        status: Only orders with this status.
        limit: Max orders to return.

    Returns:
        OrderListResponse: The orders.
    """
    return order_service.list_orders(get_mcp_customer().customer_id, status, limit)


def get_my_order(order_id: str) -> OrderResponse:
    """Get one of the logged in customer's orders.

    Args:
        order_id: The order id.

    Returns:
        OrderResponse: The order.
    """
    return order_service.get_order(get_mcp_customer().customer_id, order_id)


def checkout(
    address_id: str | None = None,
    shipping_method: ShippingMethod = ShippingMethod.STANDARD,
    notes: str | None = None,
    confirmed: bool = False,
) -> OrderResponse:
    """Place an order for everything in the cart, after the user confirms the total.

    Uses the saved address with ``address_id``, or the default address.

    Args:
        address_id: Id of a saved address.
        shipping_method: STANDARD or EXPRESS. Use get_shipping_options to compare.
        notes: Delivery notes.
        confirmed: Set to true only after the user has seen the total and agreed.

    Returns:
        OrderResponse: The created order.

    Raises:
        ToolError: If the user has not confirmed.
    """
    customer = get_mcp_customer()
    if not confirmed:
        raise ToolError(
            "Show the user the cart and shipping fee, ask them to confirm, "
            "then call checkout again with confirmed=true."
        )
    data = CheckoutRequest(address_id=address_id, shipping_method=shipping_method, notes=notes)
    return order_service.checkout(customer, data)


def cancel_my_order(order_id: str, confirmed: bool = False) -> OrderResponse:
    """Cancel an order that has not shipped and return its stock, after the user confirms.

    Args:
        order_id: The order id.
        confirmed: Set to true only after the user agreed to cancel.

    Returns:
        OrderResponse: The cancelled order.

    Raises:
        ToolError: If the user has not confirmed.
    """
    customer = get_mcp_customer()
    if not confirmed:
        raise ToolError("Ask the user to confirm, then call cancel_my_order again with confirmed=true.")
    return order_service.cancel_order(customer.customer_id, order_id)


def admin_update_order_status(order_id: str, status: OrderStatus) -> OrderResponse:
    """Confirm or cancel any order. Shipping statuses use the shipment tools. Admin only.

    Args:
        order_id: The order id.
        status: The new status.

    Returns:
        OrderResponse: The updated order.
    """
    get_mcp_admin()
    return order_service.update_order_status(order_id, status)


def register(mcp: FastMCP) -> None:
    """Register the order tools.

    Args:
        mcp: The FastMCP server.
    """
    register_tool_group(
        mcp,
        read_tools=[list_my_orders, get_my_order],
        change_tools=[checkout, cancel_my_order, admin_update_order_status],
    )
