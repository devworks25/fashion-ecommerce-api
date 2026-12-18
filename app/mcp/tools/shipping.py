"""Shipping tools for the MCP server."""

from fastmcp import FastMCP

from app.mcp.tools.common import get_mcp_admin, get_mcp_customer, register_tool_group
from app.shipping import service as shipping_service
from app.shipping.schemas import (
    PublicTrackingResponse,
    ShipmentCreate,
    ShipmentResponse,
    ShipmentStatus,
    ShippingQuoteResponse,
    TrackingEventCreate,
)

def get_shipping_options() -> ShippingQuoteResponse:
    """Show shipping methods, fees and delivery dates for the customer's cart.

    Returns:
        ShippingQuoteResponse: The shipping options.
    """
    return shipping_service.quote_cart(get_mcp_customer().customer_id)


def track_shipment(tracking_number: str) -> PublicTrackingResponse:
    """Track a shipment by tracking number. Anyone can use this.

    Args:
        tracking_number: The tracking number.

    Returns:
        PublicTrackingResponse: Status and history.
    """
    return shipping_service.track_shipment(tracking_number)


def get_my_order_shipment(order_id: str) -> ShipmentResponse:
    """Show the shipment and tracking history of one of my orders.

    Args:
        order_id: The order id.

    Returns:
        ShipmentResponse: The shipment.
    """
    return shipping_service.get_shipment_for_customer_order(get_mcp_customer().customer_id, order_id)


def admin_create_shipment(
    order_id: str,
    carrier: str | None = None,
    tracking_number: str | None = None,
) -> ShipmentResponse:
    """Ship a CONFIRMED order. The order becomes SHIPPED. Admin only.

    Args:
        order_id: The order id.
        carrier: Carrier name. Defaults to the store carrier.
        tracking_number: Carrier tracking number. Made automatically when empty.

    Returns:
        ShipmentResponse: The new shipment.
    """
    get_mcp_admin()
    data = ShipmentCreate(order_id=order_id, carrier=carrier, tracking_number=tracking_number)
    return shipping_service.create_shipment(data)


def admin_add_tracking_event(
    shipment_id: str,
    status: ShipmentStatus,
    location: str | None = None,
    description: str | None = None,
) -> ShipmentResponse:
    """Add a tracking update. DELIVERED and RETURNED also update the order. Admin only.

    Args:
        shipment_id: The shipment id.
        status: New shipment status.
        location: Where the shipment is.
        description: What happened.

    Returns:
        ShipmentResponse: The updated shipment.
    """
    get_mcp_admin()
    data = TrackingEventCreate(status=status, location=location, description=description)
    return shipping_service.add_tracking_event(shipment_id, data)


def register(mcp: FastMCP) -> None:
    """Register the shipping tools.

    Args:
        mcp: The FastMCP server.
    """
    register_tool_group(
        mcp,
        read_tools=[get_shipping_options, track_shipment, get_my_order_shipment],
        add_tools=[admin_create_shipment],
        change_tools=[admin_add_tracking_event],
    )
