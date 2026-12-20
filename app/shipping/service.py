"""Shipping rules: rates, delivery estimates, shipments and tracking.

Order status follows the shipment, inside the same DynamoDB transaction:
creating a shipment moves the order CONFIRMED -> SHIPPED, a DELIVERED event
moves it to DELIVERED, and a RETURNED event moves it to RETURNED and puts
the stock back.
"""

import secrets
import uuid
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

from app.cart import service as cart_service
from app.cart.service import round_money
from app.core.database import decode_page_token, encode_page_token, run_transaction, utc_now_iso
from app.core.exceptions import ConflictError, NotFoundError
from app.inventory import service as inventory_service
from app.order import repository as order_repository
from app.shipping import repository
from app.shipping.schemas import (
    PublicTrackingResponse,
    ShipmentCreate,
    ShipmentListResponse,
    ShipmentResponse,
    ShipmentStatus,
    ShippingMethod,
    ShippingOption,
    ShippingQuoteResponse,
    TrackingEventCreate,
)
from app.store_config.service import get_store_rules

METHOD_DETAILS = {
    ShippingMethod.STANDARD: {
        "name": "Standard Delivery",
        "description": "Delivered in a few working days. Free above the free shipping threshold.",
    },
    ShippingMethod.EXPRESS: {
        "name": "Express Delivery",
        "description": "Priority dispatch and faster delivery.",
    },
}

ALLOWED_SHIPMENT_CHANGES = {
    ShipmentStatus.LABEL_CREATED: [
        ShipmentStatus.IN_TRANSIT,
        ShipmentStatus.OUT_FOR_DELIVERY,
        ShipmentStatus.DELIVERED,
    ],
    ShipmentStatus.IN_TRANSIT: [
        ShipmentStatus.OUT_FOR_DELIVERY,
        ShipmentStatus.DELIVERED,
        ShipmentStatus.FAILED_DELIVERY,
    ],
    ShipmentStatus.OUT_FOR_DELIVERY: [ShipmentStatus.DELIVERED, ShipmentStatus.FAILED_DELIVERY],
    ShipmentStatus.FAILED_DELIVERY: [ShipmentStatus.OUT_FOR_DELIVERY, ShipmentStatus.RETURNED],
    ShipmentStatus.DELIVERED: [],
    ShipmentStatus.RETURNED: [],
}

DEFAULT_EVENT_TEXT = {
    ShipmentStatus.LABEL_CREATED: "Shipment created and handed to the carrier.",
    ShipmentStatus.IN_TRANSIT: "Shipment is on the way.",
    ShipmentStatus.OUT_FOR_DELIVERY: "Shipment is out for delivery.",
    ShipmentStatus.FAILED_DELIVERY: "Delivery attempt failed.",
    ShipmentStatus.DELIVERED: "Shipment delivered.",
    ShipmentStatus.RETURNED: "Shipment returned to the store.",
}


def get_method_fee(method: ShippingMethod) -> Decimal:
    """Return the base fee of a shipping method.

    Args:
        method: The shipping method.

    Returns:
        Decimal: The fee before any free shipping discount.
    """
    rules = get_store_rules()
    if method == ShippingMethod.EXPRESS:
        return round_money(Decimal(str(rules.express_shipping_fee)))
    return round_money(Decimal(str(rules.shipping_fee)))


def get_method_days(method: ShippingMethod) -> int:
    """Return how many delivery days a method takes.

    Args:
        method: The shipping method.

    Returns:
        int: Working days to deliver.
    """
    rules = get_store_rules()
    if method == ShippingMethod.EXPRESS:
        return rules.express_delivery_days
    return rules.standard_delivery_days


def calculate_fee(method: ShippingMethod, subtotal: Decimal) -> Decimal:
    """Work out the shipping fee for an order.

    Standard delivery is free when the subtotal reaches the free shipping
    threshold. Express delivery is always charged.

    Args:
        method: The shipping method.
        subtotal: The order subtotal.

    Returns:
        Decimal: The shipping fee.
    """
    threshold = Decimal(str(get_store_rules().free_shipping_threshold))
    if method == ShippingMethod.STANDARD and subtotal >= threshold:
        return Decimal("0.00")
    return get_method_fee(method)


def estimate_delivery_date(method: ShippingMethod, start: date | None = None) -> str:
    """Estimate the delivery date, counting working days (Sundays skipped).

    Args:
        method: The shipping method.
        start: Day the order is placed. Defaults to today (UTC).

    Returns:
        str: The date as YYYY-MM-DD.
    """
    current = start or datetime.now(timezone.utc).date()
    days_left = get_method_days(method)
    while days_left > 0:
        current = current + timedelta(days=1)
        if current.weekday() != 6:
            days_left -= 1
    return current.isoformat()


def build_quote(subtotal: float) -> ShippingQuoteResponse:
    """Return every shipping option with its fee and delivery estimate.

    Args:
        subtotal: The order subtotal.

    Returns:
        ShippingQuoteResponse: The shipping options.
    """
    rules = get_store_rules()
    subtotal_amount = round_money(Decimal(str(subtotal)))
    options = []
    for method in ShippingMethod:
        fee = calculate_fee(method, subtotal_amount)
        options.append(
            ShippingOption(
                method=method,
                name=METHOD_DETAILS[method]["name"],
                description=METHOD_DETAILS[method]["description"],
                fee=float(fee),
                currency=rules.currency,
                is_free=fee == 0,
                estimated_days=get_method_days(method),
                estimated_delivery_date=estimate_delivery_date(method),
            )
        )
    return ShippingQuoteResponse(
        subtotal=float(subtotal_amount),
        currency=rules.currency,
        free_shipping_threshold=rules.free_shipping_threshold,
        options=options,
    )


def quote_cart(customer_id: str) -> ShippingQuoteResponse:
    """Return shipping options for the customer's current cart.

    Args:
        customer_id: The Okta user id.

    Returns:
        ShippingQuoteResponse: The shipping options for the cart subtotal.
    """
    cart = cart_service.get_cart(customer_id)
    return build_quote(cart.subtotal)


def build_shipment_response(item: dict) -> ShipmentResponse:
    """Convert a shipment record into the API model.

    Args:
        item: The shipment record from DynamoDB.

    Returns:
        ShipmentResponse: The shipment as returned by the API.
    """
    return ShipmentResponse(**item)


def build_tracking_number() -> str:
    """Create a random tracking number for the store carrier.

    Returns:
        str: For example ``FS4821937750``.
    """
    return "FS" + str(secrets.randbelow(10**10)).zfill(10)


def build_event(status: ShipmentStatus, location: str | None, description: str | None, occurred_at: str) -> dict:
    """Build one tracking event record.

    Args:
        status: The shipment status.
        location: Where it happened.
        description: What happened. A default text is used when empty.
        occurred_at: When it happened.

    Returns:
        dict: The tracking event.
    """
    return {
        "status": status.value,
        "location": location,
        "description": description or DEFAULT_EVENT_TEXT[status],
        "occurred_at": occurred_at,
    }


def create_shipment(data: ShipmentCreate) -> ShipmentResponse:
    """Ship a confirmed order: create the shipment and mark the order SHIPPED.

    Args:
        data: Order id, carrier and optional tracking number.

    Returns:
        ShipmentResponse: The new shipment.

    Raises:
        NotFoundError: If the order does not exist.
        ConflictError: If the order is not CONFIRMED or was already shipped.
    """
    order = order_repository.find_order_by_id(data.order_id)
    if order is None:
        raise NotFoundError(f"Order {data.order_id} was not found.")
    if order["order_status"] != "CONFIRMED":
        raise ConflictError(f"Only CONFIRMED orders can be shipped. This order is {order['order_status']}.")

    tracking_number = data.tracking_number.upper() if data.tracking_number else build_tracking_number()
    if repository.find_shipment_by_tracking_number(tracking_number):
        raise ConflictError(f"Tracking number {tracking_number} is already used.")

    method = ShippingMethod(order.get("shipping_method") or ShippingMethod.STANDARD.value)
    now = utc_now_iso()
    shipment = {
        # Competing requests for one tracking number must use the same conditional put key.
        "shipment_id": str(uuid.uuid5(uuid.NAMESPACE_URL, f"fashion-store:tracking:{tracking_number}")),
        "order_id": order["order_id"],
        "customer_id": order["customer_id"],
        "carrier": data.carrier or get_store_rules().default_carrier,
        "tracking_number": tracking_number,
        "shipping_method": method.value,
        "shipment_status": ShipmentStatus.LABEL_CREATED.value,
        "estimated_delivery_date": order.get("estimated_delivery_date") or estimate_delivery_date(method),
        "shipping_address": order["shipping_address"],
        "events": [build_event(ShipmentStatus.LABEL_CREATED, data.location, None, now)],
        "shipped_at": now,
        "delivered_at": None,
        "created_at": now,
        "updated_at": now,
    }

    order_update = order_repository.build_status_change_action(
        order["customer_id"],
        order["order_id"],
        "SHIPPED",
        ["CONFIRMED"],
        now,
        extra_fields={"shipment_id": shipment["shipment_id"], "tracking_number": tracking_number},
    )
    actions = [repository.build_put_shipment_action(shipment), order_update]
    run_transaction(actions, ConflictError, "The order changed or the tracking number is already used.")
    return build_shipment_response(shipment)


def find_shipment_record(shipment_id: str) -> dict:
    """Read a shipment record or fail.

    Args:
        shipment_id: The shipment id.

    Returns:
        dict: The shipment record.

    Raises:
        NotFoundError: If the shipment does not exist.
    """
    item = repository.find_shipment_by_id(shipment_id)
    if item is None:
        raise NotFoundError(f"Shipment {shipment_id} was not found.")
    return item


def get_shipment(shipment_id: str) -> ShipmentResponse:
    """Return a shipment (admin).

    Args:
        shipment_id: The shipment id.

    Returns:
        ShipmentResponse: The shipment.
    """
    return build_shipment_response(find_shipment_record(shipment_id))


def get_shipment_for_customer_order(customer_id: str, order_id: str) -> ShipmentResponse:
    """Return the shipment of one of the customer's own orders.

    Args:
        customer_id: The Okta user id.
        order_id: The order id.

    Returns:
        ShipmentResponse: The shipment.

    Raises:
        NotFoundError: If the order is not theirs or has not shipped yet.
    """
    if order_repository.find_order(customer_id, order_id) is None:
        raise NotFoundError(f"Order {order_id} was not found.")
    item = repository.find_shipment_by_order(order_id)
    if item is None:
        raise NotFoundError("This order has not shipped yet.")
    return build_shipment_response(item)


def track_shipment(tracking_number: str) -> PublicTrackingResponse:
    """Public tracking by tracking number, without personal details.

    Args:
        tracking_number: The tracking number.

    Returns:
        PublicTrackingResponse: Status, destination city and history.

    Raises:
        NotFoundError: If the tracking number is unknown.
    """
    item = repository.find_shipment_by_tracking_number(tracking_number.upper())
    if item is None:
        raise NotFoundError(f"No shipment found for tracking number {tracking_number}.")
    return PublicTrackingResponse(
        tracking_number=item["tracking_number"],
        carrier=item["carrier"],
        shipping_method=item["shipping_method"],
        shipment_status=item["shipment_status"],
        destination_city=item.get("shipping_address", {}).get("city"),
        estimated_delivery_date=item.get("estimated_delivery_date"),
        delivered_at=item.get("delivered_at"),
        events=item.get("events", []),
    )


def add_tracking_event(shipment_id: str, data: TrackingEventCreate) -> ShipmentResponse:
    """Record a tracking update and move the shipment (and order) status.

    Args:
        shipment_id: The shipment id.
        data: New status, location and description.

    Returns:
        ShipmentResponse: The updated shipment.

    Raises:
        ConflictError: If the status change is not allowed.
    """
    shipment = find_shipment_record(shipment_id)
    current_status = ShipmentStatus(shipment["shipment_status"])
    if data.status not in ALLOWED_SHIPMENT_CHANGES[current_status]:
        raise ConflictError(f"A shipment cannot go from {current_status.value} to {data.status.value}.")

    now = utc_now_iso()
    event = build_event(data.status, data.location, data.description, now)
    delivered_at = now if data.status == ShipmentStatus.DELIVERED else None
    actions = [
        repository.build_add_event_action(
            shipment_id, event, data.status.value, current_status.value, now, delivered_at
        )
    ]

    if data.status == ShipmentStatus.DELIVERED:
        actions.append(
            order_repository.build_status_change_action(
                shipment["customer_id"], shipment["order_id"], "DELIVERED", ["SHIPPED"], now
            )
        )
    if data.status == ShipmentStatus.RETURNED:
        actions.append(
            order_repository.build_status_change_action(
                shipment["customer_id"], shipment["order_id"], "RETURNED", ["SHIPPED"], now
            )
        )
        actions.extend(inventory_service.build_return_actions(get_order_quantities(shipment)))

    run_transaction(actions, ConflictError, "The shipment changed at the same time. Please refresh and try again.")
    return get_shipment(shipment_id)


def get_order_quantities(shipment: dict) -> dict[str, int]:
    """Return the units per SKU of the order behind a shipment.

    Args:
        shipment: The shipment record.

    Returns:
        dict[str, int]: Units per SKU.
    """
    order = order_repository.find_order(shipment["customer_id"], shipment["order_id"])
    quantities = {}
    for line in order.get("items", []):
        quantities[line["sku"]] = quantities.get(line["sku"], 0) + int(line["quantity"])
    return quantities


def list_shipments(
    shipment_status: ShipmentStatus,
    limit: int = 20,
    next_token: str | None = None,
) -> ShipmentListResponse:
    """List shipments with one status, oldest first (admin work queue).

    Args:
        shipment_status: The status to list.
        limit: Page size.
        next_token: Token from the previous page.

    Returns:
        ShipmentListResponse: Shipments and the next page token.
    """
    items, last_key = repository.query_shipments_by_status(
        shipment_status.value, limit, decode_page_token(next_token)
    )
    shipments = []
    for item in items:
        shipments.append(build_shipment_response(item))
    return ShipmentListResponse(items=shipments, next_token=encode_page_token(last_key))
