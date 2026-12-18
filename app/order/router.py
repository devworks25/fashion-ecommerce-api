"""Checkout and order history endpoints mounted at /api/v1/orders. All routes are protected."""

from fastapi import APIRouter, Depends, Query, status

from app.auth.dependencies import get_current_customer, require_admin
from app.auth.schemas import CurrentCustomer
from app.order import service
from app.order.schemas import CheckoutRequest, OrderListResponse, OrderResponse, OrderStatus, OrderStatusUpdate

router = APIRouter()


@router.post("/checkout", response_model=OrderResponse, status_code=status.HTTP_201_CREATED, summary="Place order")
def checkout(data: CheckoutRequest, current: CurrentCustomer = Depends(get_current_customer)):
    """Place an order from the cart.

    The Okta token is verified first. Then stock is checked, deducted, the
    cart is cleared and the order is created in one transaction.

    Args:
        data: Address and notes.
        current: The logged in customer.

    Returns:
        OrderResponse: The created order.
    """
    return service.checkout(current, data)


@router.get("", response_model=OrderListResponse, summary="My order history")
def list_my_orders(
    order_status: OrderStatus | None = Query(None, alias="status"),
    limit: int = Query(20, ge=1, le=100),
    next_token: str | None = None,
    current: CurrentCustomer = Depends(get_current_customer),
):
    """Return the logged in customer's orders, newest first.

    Args:
        order_status: Only orders with this status.
        limit: Page size.
        next_token: Token for the next page.
        current: The logged in customer.

    Returns:
        OrderListResponse: Orders and the next page token.
    """
    return service.list_orders(current.customer_id, order_status, limit, next_token)


@router.get("/{order_id}", response_model=OrderResponse, summary="Get my order")
def get_my_order(order_id: str, current: CurrentCustomer = Depends(get_current_customer)):
    """Return one of the logged in customer's orders.

    Args:
        order_id: The order id.
        current: The logged in customer.

    Returns:
        OrderResponse: The order.
    """
    return service.get_order(current.customer_id, order_id)


@router.post("/{order_id}/cancel", response_model=OrderResponse, summary="Cancel my order")
def cancel_my_order(order_id: str, current: CurrentCustomer = Depends(get_current_customer)):
    """Cancel an order that has not shipped yet and put its stock back.

    Args:
        order_id: The order id.
        current: The logged in customer.

    Returns:
        OrderResponse: The cancelled order.
    """
    return service.cancel_order(current.customer_id, order_id)


@router.get(
    "/admin/{order_id}",
    response_model=OrderResponse,
    summary="Get any order (admin)",
    dependencies=[Depends(require_admin)],
)
def get_any_order(order_id: str):
    """Return any order by id. Admin only.

    Args:
        order_id: The order id.

    Returns:
        OrderResponse: The order.
    """
    return service.get_order_for_admin(order_id)


@router.patch(
    "/admin/{order_id}/status",
    response_model=OrderResponse,
    summary="Change order status (admin)",
    dependencies=[Depends(require_admin)],
)
def update_order_status(order_id: str, data: OrderStatusUpdate):
    """Move an order to a new status. Admin only.

    Args:
        order_id: The order id.
        data: The new status.

    Returns:
        OrderResponse: The updated order.
    """
    return service.update_order_status(order_id, data.status)
