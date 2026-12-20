"""Checkout and order processing.

Checkout flow:
    auth check (route dependency) -> stock check -> shipping fee ->
    deduct stock -> clear cart -> create order

The last three steps run as one DynamoDB transaction, so stock is never
deducted without an order, and an order is never created without stock.
SHIPPED, DELIVERED and RETURNED are set by the shipping module.
"""

import hashlib
import json
import uuid
from datetime import datetime, timezone
from decimal import Decimal

from app.auth.schemas import CurrentCustomer
from app.cart import service as cart_service
from app.cart.service import round_money
from app.core.database import decode_page_token, encode_page_token, run_transaction, utc_now_iso
from app.core.exceptions import BadRequestError, ConflictError, NotFoundError, OutOfStockError
from app.customer import repository as customer_repository
from app.customer import service as customer_service
from app.customer.schemas import AddressBase
from app.inventory import service as inventory_service
from app.inventory.schemas import StockCheckItem
from app.order import repository
from app.order.schemas import CheckoutRequest, OrderListResponse, OrderResponse, OrderStatus
from app.shipping import service as shipping_service

ALLOWED_STATUS_CHANGES = {
    OrderStatus.PENDING: [OrderStatus.CONFIRMED, OrderStatus.CANCELLED],
    OrderStatus.CONFIRMED: [OrderStatus.CANCELLED],
    OrderStatus.SHIPPED: [],
    OrderStatus.DELIVERED: [],
    OrderStatus.CANCELLED: [],
    OrderStatus.RETURNED: [],
}
SHIPPING_STATUSES = [OrderStatus.SHIPPED, OrderStatus.DELIVERED, OrderStatus.RETURNED]
CUSTOMER_CANCELLABLE = [OrderStatus.PENDING.value, OrderStatus.CONFIRMED.value]


def build_order_id() -> str:
    """Create a readable, unique order id.

    Returns:
        str: For example ``ORD-20261218-9F2A1C3B7D``.
    """
    today = datetime.now(timezone.utc).strftime("%Y%m%d")
    return f"ORD-{today}-{uuid.uuid4().hex[:10].upper()}"


def build_order_response(item: dict) -> OrderResponse:
    """Convert an order record into the API model.

    Args:
        item: The order record from DynamoDB.

    Returns:
        OrderResponse: The order as returned by the API.
    """
    return OrderResponse(**item)


def resolve_shipping_address(customer_id: str, data: CheckoutRequest) -> dict:
    """Pick the shipping address for an order.

    Uses, in order: the address sent in the request, the saved address with
    ``address_id``, or the customer's default saved address.

    Args:
        customer_id: The Okta user id.
        data: The checkout request.

    Returns:
        dict: The address to ship to.

    Raises:
        BadRequestError: If no address can be found.
    """
    if data.shipping_address:
        return data.shipping_address.model_dump()

    if customer_repository.find_customer_by_id(customer_id) is None:
        raise BadRequestError("Send a shipping_address, or create your profile and save an address first.")

    if data.address_id:
        address = customer_service.get_address(customer_id, data.address_id)
    else:
        address = customer_service.get_default_address(customer_id)
    if address is None:
        raise BadRequestError("You have no saved address. Add one or send a shipping_address.")
    return AddressBase(**address.model_dump()).model_dump()


def build_quote_id(order: dict) -> str:
    """Fingerprint what a customer agrees to: items, prices, total and destination.

    Args:
        order: An order record made by ``build_order``.

    Returns:
        str: A hash that changes when any of those values change.
    """
    lines = sorted([line["sku"], line["quantity"], str(line["unit_price"])] for line in order["items"])
    agreed = [lines, str(order["total"]), order["currency"], order["shipping_method"], order["shipping_address"]]
    return hashlib.sha256(json.dumps(agreed, sort_keys=True).encode("utf-8")).hexdigest()


def build_order(current: CurrentCustomer, data: CheckoutRequest) -> dict:
    """Build the order for the current cart without saving it.

    Args:
        current: The logged in customer (token already verified).
        data: Address, shipping method and notes.

    Returns:
        dict: The order record, ready to save.

    Raises:
        BadRequestError: If the cart is empty or no address is available.
        OutOfStockError: If any item does not have enough stock.
    """
    customer_id = current.customer_id
    shipping_address = resolve_shipping_address(customer_id, data)

    cart = cart_service.get_cart(customer_id)
    if not cart.items:
        raise BadRequestError("Your cart is empty.")

    unavailable = []
    for line in cart.items:
        if line.available_quantity >= line.quantity and not line.is_available:
            unavailable.append(line.sku)
    if unavailable:
        raise BadRequestError(
            "Some items are no longer sold. Remove them from your cart.",
            details={"skus": unavailable},
        )

    stock_items = []
    for line in cart.items:
        stock_items.append(StockCheckItem(sku=line.sku, quantity=line.quantity))
    stock_check = inventory_service.check_availability(stock_items)
    if not stock_check.all_available:
        shortages = []
        for result in stock_check.items:
            if not result.is_available:
                shortages.append(result.model_dump())
        raise OutOfStockError("Some items do not have enough stock.", details={"items": shortages})

    order_items = []
    quantities_by_sku = {}
    subtotal = Decimal("0")
    item_count = 0
    for line in cart.items:
        unit_price = Decimal(str(line.unit_price))
        line_total = round_money(unit_price * line.quantity)
        subtotal += line_total
        item_count += line.quantity
        quantities_by_sku[line.sku] = line.quantity
        order_items.append(
            {
                "product_id": line.product_id,
                "sku": line.sku,
                "name": line.name,
                "size": line.size,
                "color": line.color,
                "image_url": line.image_url,
                "unit_price": unit_price,
                "quantity": line.quantity,
                "line_total": line_total,
            }
        )

    subtotal = round_money(subtotal)
    shipping_fee = shipping_service.calculate_fee(data.shipping_method, subtotal)
    now = utc_now_iso()
    order = {
        "customer_id": customer_id,
        "order_id": build_order_id(),
        "order_status": OrderStatus.CONFIRMED.value,
        "order_date": now,
        "items": order_items,
        "item_count": item_count,
        "subtotal": subtotal,
        "shipping_fee": shipping_fee,
        "total": round_money(subtotal + shipping_fee),
        "currency": cart.currency,
        "shipping_address": shipping_address,
        "shipping_method": data.shipping_method.value,
        "estimated_delivery_date": shipping_service.estimate_delivery_date(data.shipping_method),
        "notes": data.notes,
        "created_at": now,
        "updated_at": now,
    }

    return order


def checkout(current: CurrentCustomer, data: CheckoutRequest, expected_quote_id: str | None = None) -> OrderResponse:
    """Place an order from the logged in customer's cart.

    Args:
        current: The logged in customer (token already verified).
        data: Address, shipping method and notes.
        expected_quote_id: ``build_quote_id`` of what the customer confirmed. When
            given, the order is placed only if it still matches.

    Returns:
        OrderResponse: The created order.

    Raises:
        BadRequestError: If the cart is empty or no address is available.
        OutOfStockError: If any item does not have enough stock.
        ConflictError: If the cart, total or address changed after the customer confirmed.
    """
    order = build_order(current, data)
    if expected_quote_id is not None and build_quote_id(order) != expected_quote_id:
        raise ConflictError(
            "The cart, total or address changed after you confirmed, so no order was placed. "
            "Call checkout again to review it."
        )

    customer_id = current.customer_id
    quantities_by_sku = {}
    for line in order["items"]:
        quantities_by_sku[line["sku"]] = line["quantity"]
    actions = inventory_service.build_deduct_actions(quantities_by_sku)
    actions.extend(cart_service.build_checkout_delete_actions(customer_id, quantities_by_sku))
    actions.append(repository.build_put_order_action(order))
    run_transaction(
        actions,
        OutOfStockError,
        "Stock or your cart changed while placing the order. Please review your cart and try again.",
    )
    return build_order_response(order)


def list_orders(
    customer_id: str,
    order_status: OrderStatus | None = None,
    limit: int = 20,
    next_token: str | None = None,
) -> OrderListResponse:
    """Return a customer's order history, newest first.

    Args:
        customer_id: The Okta user id.
        order_status: Only orders with this status, if given.
        limit: Page size.
        next_token: Token from the previous page.

    Returns:
        OrderListResponse: Orders and the next page token.
    """
    start_key = decode_page_token(next_token)
    if order_status:
        items, last_key = repository.query_orders_by_status(customer_id, order_status.value, limit, start_key)
    else:
        items, last_key = repository.query_orders_by_date(customer_id, limit, start_key)

    orders = []
    for item in items:
        orders.append(build_order_response(item))
    orders.sort(key=get_order_date, reverse=True)
    return OrderListResponse(items=orders, next_token=encode_page_token(last_key))


def get_order_date(order: OrderResponse) -> str:
    """Sort helper that returns the order date.

    Args:
        order: An order.

    Returns:
        str: The order date.
    """
    return order.order_date


def get_order(customer_id: str, order_id: str) -> OrderResponse:
    """Return one order of a customer.

    Args:
        customer_id: The Okta user id.
        order_id: The order id.

    Returns:
        OrderResponse: The order.

    Raises:
        NotFoundError: If the order does not exist for this customer.
    """
    item = repository.find_order(customer_id, order_id)
    if item is None:
        raise NotFoundError(f"Order {order_id} was not found.")
    return build_order_response(item)


def get_order_for_admin(order_id: str) -> OrderResponse:
    """Return any order by id (admin).

    Args:
        order_id: The order id.

    Returns:
        OrderResponse: The order.

    Raises:
        NotFoundError: If the order does not exist.
    """
    item = repository.find_order_by_id(order_id)
    if item is None:
        raise NotFoundError(f"Order {order_id} was not found.")
    return build_order_response(item)


def cancel_and_restock(order: OrderResponse, allowed_statuses: list[str]) -> OrderResponse:
    """Cancel an order and put its stock back in one transaction.

    Args:
        order: The order to cancel.
        allowed_statuses: Statuses the order may have for the cancel to work.

    Returns:
        OrderResponse: The cancelled order.
    """
    now = utc_now_iso()
    quantities_by_sku = {}
    for line in order.items:
        quantities_by_sku[line.sku] = quantities_by_sku.get(line.sku, 0) + line.quantity

    actions = [
        repository.build_status_change_action(
            order.customer_id, order.order_id, OrderStatus.CANCELLED.value, allowed_statuses, now
        )
    ]
    actions.extend(inventory_service.build_return_actions(quantities_by_sku))
    run_transaction(actions, ConflictError, "The order status changed. Please refresh and try again.")
    return get_order(order.customer_id, order.order_id)


def cancel_order(customer_id: str, order_id: str) -> OrderResponse:
    """Let a customer cancel their own order before it ships.

    Args:
        customer_id: The Okta user id.
        order_id: The order id.

    Returns:
        OrderResponse: The cancelled order.

    Raises:
        ConflictError: If the order has already shipped or was cancelled.
    """
    order = get_order(customer_id, order_id)
    if order.order_status.value not in CUSTOMER_CANCELLABLE:
        raise ConflictError(f"Order is {order.order_status.value} and can no longer be cancelled.")
    return cancel_and_restock(order, CUSTOMER_CANCELLABLE)


def update_order_status(order_id: str, new_status: OrderStatus) -> OrderResponse:
    """Move an order to a new status (admin). Cancelling puts stock back.

    SHIPPED, DELIVERED and RETURNED are not set here. They come from the
    shipping module, so the order and its shipment always agree.

    Args:
        order_id: The order id.
        new_status: The status to set.

    Returns:
        OrderResponse: The updated order.

    Raises:
        ConflictError: If the status change is not allowed.
    """
    if new_status in SHIPPING_STATUSES:
        raise ConflictError(
            f"{new_status.value} is set by shipping. Use POST /api/v1/shipping/shipments to ship, "
            "and POST /api/v1/shipping/shipments/{shipment_id}/events for delivery updates."
        )
    order = get_order_for_admin(order_id)
    allowed_next = ALLOWED_STATUS_CHANGES[order.order_status]
    if new_status not in allowed_next:
        raise ConflictError(f"An order cannot go from {order.order_status.value} to {new_status.value}.")

    if new_status == OrderStatus.CANCELLED:
        return cancel_and_restock(order, [order.order_status.value])

    action = repository.build_status_change_action(
        order.customer_id, order.order_id, new_status.value, [order.order_status.value], utc_now_iso()
    )
    run_transaction([action], ConflictError, "The order status changed. Please refresh and try again.")
    return get_order(order.customer_id, order.order_id)
