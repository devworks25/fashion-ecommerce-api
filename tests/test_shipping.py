"""Tests for shipping rates, shipments, tracking and order status sync."""

from datetime import date

from app.shipping import service as shipping_service
from app.shipping.schemas import ShippingMethod
from tests.conftest import ADMIN, CUSTOMER, OTHER_CUSTOMER, create_sample_product, make_client_for

ADDRESS = {
    "full_name": "Riya Patel",
    "phone": "+91 98765 00000",
    "line1": "12 MG Road",
    "city": "Pune",
    "state": "Maharashtra",
    "postal_code": "411001",
}


def place_order(price: float = 1000.0, quantity: int = 1, method: str = "STANDARD", stock: int = 5) -> dict:
    """Create a product, add it to the customer's cart and check out.

    Args:
        price: Product price.
        quantity: Units to buy.
        method: Shipping method.
        stock: Starting stock per SKU.

    Returns:
        dict: The created order.
    """
    product = create_sample_product(make_client_for(ADMIN), stock=stock, price=price)
    shopper = make_client_for(CUSTOMER)
    sku = product["variants"][0]["sku"]
    shopper.post("/api/v1/cart/items", json={"product_id": product["product_id"], "sku": sku, "quantity": quantity})
    response = shopper.post(
        "/api/v1/orders/checkout",
        json={"shipping_address": ADDRESS, "shipping_method": method},
    )
    assert response.status_code == 201, response.text
    return response.json()


def test_quote_gives_free_standard_shipping_above_threshold(client):
    """Standard is free from the threshold up; express is always charged."""
    small = client.get("/api/v1/shipping/quote", params={"subtotal": 500}).json()
    large = client.get("/api/v1/shipping/quote", params={"subtotal": 2500}).json()

    small_fees = {option["method"]: option["fee"] for option in small["options"]}
    large_fees = {option["method"]: option["fee"] for option in large["options"]}
    assert small_fees == {"STANDARD": 99.0, "EXPRESS": 199.0}
    assert large_fees == {"STANDARD": 0.0, "EXPRESS": 199.0}


def test_delivery_estimate_skips_sundays():
    """Working days are counted without Sundays."""
    saturday = date(2026, 12, 19)
    assert shipping_service.estimate_delivery_date(ShippingMethod.EXPRESS, saturday) == "2026-12-22"


def test_express_checkout_charges_express_fee():
    """Checkout uses the chosen shipping method for fee and delivery date."""
    order = place_order(price=2500.0, method="EXPRESS")
    assert order["shipping_method"] == "EXPRESS"
    assert order["shipping_fee"] == 199.0
    assert order["total"] == 2699.0
    assert order["estimated_delivery_date"]


def test_create_shipment_marks_order_shipped_once():
    """Shipping a confirmed order sets it SHIPPED; shipping it again is refused."""
    order = place_order()
    admin = make_client_for(ADMIN)

    response = admin.post("/api/v1/shipping/shipments", json={"order_id": order["order_id"], "carrier": "BlueLine"})
    assert response.status_code == 201
    shipment = response.json()
    assert shipment["shipment_status"] == "LABEL_CREATED"
    assert shipment["tracking_number"].startswith("FS")

    saved_order = admin.get(f"/api/v1/orders/admin/{order['order_id']}").json()
    assert saved_order["order_status"] == "SHIPPED"
    assert saved_order["tracking_number"] == shipment["tracking_number"]

    again = admin.post("/api/v1/shipping/shipments", json={"order_id": order["order_id"]})
    assert again.status_code == 409


def test_cancelled_order_cannot_ship():
    """Only CONFIRMED orders can be shipped."""
    order = place_order()
    make_client_for(CUSTOMER).post(f"/api/v1/orders/{order['order_id']}/cancel")
    response = make_client_for(ADMIN).post("/api/v1/shipping/shipments", json={"order_id": order["order_id"]})
    assert response.status_code == 409


def test_tracking_events_and_delivery_update_order():
    """Tracking updates follow allowed steps, and DELIVERED also delivers the order."""
    order = place_order()
    admin = make_client_for(ADMIN)
    shipment = admin.post("/api/v1/shipping/shipments", json={"order_id": order["order_id"]}).json()
    events_url = f"/api/v1/shipping/shipments/{shipment['shipment_id']}/events"

    assert admin.post(events_url, json={"status": "IN_TRANSIT", "location": "Mumbai Hub"}).status_code == 200
    assert admin.post(events_url, json={"status": "RETURNED"}).status_code == 409
    delivered = admin.post(events_url, json={"status": "DELIVERED", "location": "Pune"}).json()

    assert delivered["shipment_status"] == "DELIVERED"
    assert delivered["delivered_at"]
    assert [event["status"] for event in delivered["events"]] == ["LABEL_CREATED", "IN_TRANSIT", "DELIVERED"]
    assert admin.get(f"/api/v1/orders/admin/{order['order_id']}").json()["order_status"] == "DELIVERED"


def test_returned_shipment_restocks_and_marks_order_returned():
    """A RETURNED shipment puts the stock back and sets the order to RETURNED."""
    order = place_order(quantity=2, stock=5)
    sku = order["items"][0]["sku"]
    admin = make_client_for(ADMIN)
    shipment = admin.post("/api/v1/shipping/shipments", json={"order_id": order["order_id"]}).json()
    events_url = f"/api/v1/shipping/shipments/{shipment['shipment_id']}/events"
    assert admin.get(f"/api/v1/inventory/{sku}").json()["quantity_available"] == 3

    admin.post(events_url, json={"status": "OUT_FOR_DELIVERY"})
    admin.post(events_url, json={"status": "FAILED_DELIVERY", "description": "Customer not available"})
    returned = admin.post(events_url, json={"status": "RETURNED"})

    assert returned.status_code == 200
    assert admin.get(f"/api/v1/inventory/{sku}").json()["quantity_available"] == 5
    assert admin.get(f"/api/v1/orders/admin/{order['order_id']}").json()["order_status"] == "RETURNED"


def test_public_tracking_hides_personal_details(client):
    """Anyone can track by number, but only the city is shown."""
    order = place_order()
    shipment = make_client_for(ADMIN).post("/api/v1/shipping/shipments", json={"order_id": order["order_id"]}).json()

    tracking = client.get(f"/api/v1/shipping/track/{shipment['tracking_number'].lower()}")
    assert tracking.status_code == 200
    body = tracking.json()
    assert body["destination_city"] == "Pune"
    assert "shipping_address" not in body
    assert "customer_id" not in body


def test_customer_sees_only_own_shipment():
    """A customer can read the shipment of their own order, not someone else's."""
    order = place_order()
    make_client_for(ADMIN).post("/api/v1/shipping/shipments", json={"order_id": order["order_id"]})

    own = make_client_for(CUSTOMER).get(f"/api/v1/shipping/orders/{order['order_id']}")
    assert own.status_code == 200
    other = make_client_for(OTHER_CUSTOMER).get(f"/api/v1/shipping/orders/{order['order_id']}")
    assert other.status_code == 404


def test_admin_shipment_queue_by_status():
    """Admins can list shipments waiting in a status."""
    order = place_order()
    admin = make_client_for(ADMIN)
    admin.post("/api/v1/shipping/shipments", json={"order_id": order["order_id"]})

    queue = admin.get("/api/v1/shipping/shipments", params={"status": "LABEL_CREATED"}).json()
    assert [item["order_id"] for item in queue["items"]] == [order["order_id"]]
    assert make_client_for(CUSTOMER).get("/api/v1/shipping/shipments").status_code == 403


def test_duplicate_tracking_rejected_even_when_index_is_stale(monkeypatch):
    first, second = place_order(), place_order()
    admin = make_client_for(ADMIN)
    monkeypatch.setattr(shipping_service.repository, "find_shipment_by_tracking_number", lambda _: None)
    path = "/api/v1/shipping/shipments"
    assert admin.post(path, json={"order_id": first["order_id"], "tracking_number": "abc123"}).status_code == 201
    assert admin.post(path, json={"order_id": second["order_id"], "tracking_number": "ABC123"}).status_code == 409
    assert admin.get(f"/api/v1/orders/admin/{second['order_id']}").json()["order_status"] == "CONFIRMED"
