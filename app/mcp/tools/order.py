"""Order tools for the MCP server."""

import mcp_types
from fastmcp import Context, FastMCP
from fastmcp.exceptions import ToolError

from app.mcp.tools.common import (
    PageLimit,
    client_can_confirm,
    confirm_with_user,
    get_mcp_admin,
    get_mcp_customer,
    register_tool_group,
    uses_new_protocol,
)
from app.order import service as order_service
from app.order.schemas import CheckoutRequest, OrderListResponse, OrderResponse, OrderStatus
from app.shipping.schemas import ShippingMethod

def list_my_orders(
    status: OrderStatus | None = None, limit: PageLimit = 20, next_token: str | None = None
) -> OrderListResponse:
    """List the logged in customer's orders, newest first.

    Args:
        status: Only orders with this status.
        limit: Max orders to return.
        next_token: Token from the previous page.

    Returns:
        OrderListResponse: The orders.
    """
    return order_service.list_orders(get_mcp_customer().customer_id, status, limit, next_token)


def get_my_order(order_id: str) -> OrderResponse:
    """Get one of the logged in customer's orders.

    Args:
        order_id: The order id.

    Returns:
        OrderResponse: The order.
    """
    return order_service.get_order(get_mcp_customer().customer_id, order_id)


async def checkout(
    ctx: Context,
    address_id: str | None = None,
    shipping_method: ShippingMethod = ShippingMethod.STANDARD,
    notes: str | None = None,
    confirmed: bool = False,
) -> OrderResponse | mcp_types.InputRequiredResult:
    """Place an order for everything in the cart, after the user confirms the total.

    Uses the saved address with ``address_id``, or the default address.
    If the client supports elicitation, the user is asked directly and
    ``confirmed`` is ignored.

    Args:
        ctx: The MCP context, filled in by FastMCP.
        address_id: Id of a saved address.
        shipping_method: STANDARD or EXPRESS. Use get_shipping_options to compare.
        notes: Delivery notes.
        confirmed: Only for clients that cannot ask the user. Set to true after
            the user has seen the total and agreed.

    Returns:
        OrderResponse | InputRequiredResult: The created order, or the
        question for the user when they have not answered yet.

    Raises:
        ToolError: If the user has not confirmed.
    """
    customer = get_mcp_customer()
    data = CheckoutRequest(address_id=address_id, shipping_method=shipping_method, notes=notes)
    agreed_quote_id = None
    if client_can_confirm(ctx):
        order = order_service.build_order(customer, data)
        quote_id = order_service.build_quote_id(order)
        item_count = order["item_count"]
        question = (
            f"Place the order for {item_count} item(s), subtotal {float(order['subtotal'])} {order['currency']} "
            f"plus {shipping_method.value} shipping, total {float(order['total'])} {order['currency']}?"
        )
        answer = await confirm_with_user(ctx, question, quote_id)
        if isinstance(answer, mcp_types.InputRequiredResult):
            return answer
        if not answer:
            raise ToolError("The user did not confirm, so no order was placed.")
        # The newer protocol runs the tool again, so what the user saw comes back with the answer.
        # A retry without it matches nothing.
        agreed_quote_id = (ctx.request_state or "") if uses_new_protocol(ctx) else quote_id
    elif not confirmed:
        raise ToolError(
            "Show the user the cart and shipping fee, ask them to confirm, "
            "then call checkout again with confirmed=true."
        )
    return order_service.checkout(customer, data, agreed_quote_id)


async def cancel_my_order(
    ctx: Context, order_id: str, confirmed: bool = False
) -> OrderResponse | mcp_types.InputRequiredResult:
    """Cancel an order that has not shipped and return its stock, after the user confirms.

    If the client supports elicitation, the user is asked directly and
    ``confirmed`` is ignored.

    Args:
        ctx: The MCP context, filled in by FastMCP.
        order_id: The order id.
        confirmed: Only for clients that cannot ask the user. Set to true after
            the user agreed to cancel.

    Returns:
        OrderResponse | InputRequiredResult: The cancelled order, or the
        question for the user when they have not answered yet.

    Raises:
        ToolError: If the user has not confirmed.
    """
    customer = get_mcp_customer()
    if client_can_confirm(ctx):
        answer = await confirm_with_user(ctx, f"Cancel order {order_id}?")
        if isinstance(answer, mcp_types.InputRequiredResult):
            return answer
        if not answer:
            raise ToolError("The user did not confirm, so the order was not cancelled.")
    elif not confirmed:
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
