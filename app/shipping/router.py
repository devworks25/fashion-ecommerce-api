"""Shipping endpoints mounted at /api/v1/shipping."""

from fastapi import APIRouter, Depends, Query, status

from app.auth.dependencies import get_current_customer, require_admin
from app.auth.schemas import CurrentCustomer
from app.shipping import service
from app.shipping.schemas import (
    PublicTrackingResponse,
    ShipmentCreate,
    ShipmentListResponse,
    ShipmentResponse,
    ShipmentStatus,
    ShippingQuoteResponse,
    TrackingEventCreate,
)

router = APIRouter()


@router.get("/quote", response_model=ShippingQuoteResponse, summary="Shipping options for a subtotal")
def get_quote(subtotal: float = Query(..., ge=0, description="Order subtotal in the store currency.")):
    """Return every shipping method with its fee and delivery estimate.

    Args:
        subtotal: The order subtotal.

    Returns:
        ShippingQuoteResponse: The shipping options.
    """
    return service.build_quote(subtotal)


@router.get("/quote/cart", response_model=ShippingQuoteResponse, summary="Shipping options for my cart")
def get_cart_quote(current: CurrentCustomer = Depends(get_current_customer)):
    """Return shipping options for the logged in customer's cart.

    Args:
        current: The logged in customer.

    Returns:
        ShippingQuoteResponse: The shipping options.
    """
    return service.quote_cart(current.customer_id)


@router.get("/track/{tracking_number}", response_model=PublicTrackingResponse, summary="Track a shipment")
def track_shipment(tracking_number: str):
    """Public tracking by tracking number. No personal details are returned.

    Args:
        tracking_number: The tracking number.

    Returns:
        PublicTrackingResponse: Status and history.
    """
    return service.track_shipment(tracking_number)


@router.get("/orders/{order_id}", response_model=ShipmentResponse, summary="Shipment of my order")
def get_my_order_shipment(order_id: str, current: CurrentCustomer = Depends(get_current_customer)):
    """Return the shipment of one of my orders.

    Args:
        order_id: The order id.
        current: The logged in customer.

    Returns:
        ShipmentResponse: The shipment.
    """
    return service.get_shipment_for_customer_order(current.customer_id, order_id)


@router.post(
    "/shipments",
    response_model=ShipmentResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Ship an order (admin)",
    dependencies=[Depends(require_admin)],
)
def create_shipment(data: ShipmentCreate):
    """Create a shipment for a CONFIRMED order and mark the order SHIPPED. Admin only.

    Args:
        data: Order id, carrier and tracking number.

    Returns:
        ShipmentResponse: The new shipment.
    """
    return service.create_shipment(data)


@router.get(
    "/shipments",
    response_model=ShipmentListResponse,
    summary="List shipments by status (admin)",
    dependencies=[Depends(require_admin)],
)
def list_shipments(
    shipment_status: ShipmentStatus = Query(ShipmentStatus.LABEL_CREATED, alias="status"),
    limit: int = Query(20, ge=1, le=100),
    next_token: str | None = None,
):
    """List shipments with one status, oldest first. Admin only.

    Args:
        shipment_status: The status to list.
        limit: Page size.
        next_token: Token for the next page.

    Returns:
        ShipmentListResponse: Shipments and the next page token.
    """
    return service.list_shipments(shipment_status, limit, next_token)


@router.get(
    "/shipments/{shipment_id}",
    response_model=ShipmentResponse,
    summary="Get shipment (admin)",
    dependencies=[Depends(require_admin)],
)
def get_shipment(shipment_id: str):
    """Return any shipment. Admin only.

    Args:
        shipment_id: The shipment id.

    Returns:
        ShipmentResponse: The shipment.
    """
    return service.get_shipment(shipment_id)


@router.post(
    "/shipments/{shipment_id}/events",
    response_model=ShipmentResponse,
    summary="Add tracking update (admin)",
    dependencies=[Depends(require_admin)],
)
def add_tracking_event(shipment_id: str, data: TrackingEventCreate):
    """Record a tracking update. DELIVERED and RETURNED also update the order. Admin only.

    Args:
        shipment_id: The shipment id.
        data: New status, location and description.

    Returns:
        ShipmentResponse: The updated shipment.
    """
    return service.add_tracking_event(shipment_id, data)
