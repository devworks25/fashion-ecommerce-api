"""Tests for cart, protected checkout, stock deduction and cancellation."""

from app.cart import service as cart_service
from app.cart.schemas import CartItemAdd
from app.core.exceptions import OutOfStockError
from app.order import service as order_service
from app.order.schemas import CheckoutRequest
from tests.conftest import ADMIN, CUSTOMER, OTHER_CUSTOMER, create_sample_product, make_client_for

ADDRESS = {
    "full_name": "Riya Patel",
    "phone": "+91 98765 00000",
    "line1": "12 MG Road",
    "city": "Pune",
    "state": "Maharashtra",
    "postal_code": "411001",
}


def setup_product(stock: int = 2, price: float = 1499.0) -> tuple[dict, str]:
    """Create a product as admin and return it with its first SKU.

    Args:
        stock: Starting stock per SKU.
        price: Product price.

    Returns:
        tuple[dict, str]: The product and its first SKU.
    """
    product = create_sample_product(make_client_for(ADMIN), stock=stock, price=price)
    return product, product["variants"][0]["sku"]


def test_checkout_deducts_stock_clears_cart_and_creates_order():
    """Happy path: stock goes down, cart is emptied and the order is saved."""
    product, sku = setup_product(stock=3, price=1000.0)
    shopper = make_client_for(CUSTOMER)

    cart = shopper.post("/api/v1/cart/items", json={"product_id": product["product_id"], "sku": sku, "quantity": 2})
    assert cart.status_code == 201
    assert cart.json()["subtotal"] == 2000.0

    response = shopper.post("/api/v1/orders/checkout", json={"shipping_address": ADDRESS, "notes": "Gift wrap"})
    assert response.status_code == 201, response.text
    order = response.json()
    assert order["order_status"] == "CONFIRMED"
    assert order["subtotal"] == 2000.0
    assert order["shipping_fee"] == 0.0
    assert order["total"] == 2000.0

    assert shopper.get(f"/api/v1/inventory/{sku}").json()["quantity_available"] == 1
    assert shopper.get("/api/v1/cart").json()["items"] == []

    history = shopper.get("/api/v1/orders").json()["items"]
    assert [item["order_id"] for item in history] == [order["order_id"]]
    confirmed = shopper.get("/api/v1/orders", params={"status": "CONFIRMED"}).json()["items"]
    assert len(confirmed) == 1


def test_small_orders_pay_shipping():
    """Orders below the free shipping threshold pay the flat shipping fee."""
    product, sku = setup_product(price=500.0)
    shopper = make_client_for(CUSTOMER)
    shopper.post("/api/v1/cart/items", json={"product_id": product["product_id"], "sku": sku})
    order = shopper.post("/api/v1/orders/checkout", json={"shipping_address": ADDRESS}).json()
    assert order["shipping_fee"] == 99.0
    assert order["total"] == 599.0


def test_checkout_uses_default_saved_address():
    """Without an address in the request, the default saved address is used."""
    product, sku = setup_product()
    shopper = make_client_for(CUSTOMER)
    shopper.post("/api/v1/customers/me", json={"first_name": "Riya", "last_name": "Patel"})
    shopper.post("/api/v1/customers/me/addresses", json=ADDRESS)
    shopper.post("/api/v1/cart/items", json={"product_id": product["product_id"], "sku": sku})

    response = shopper.post("/api/v1/orders/checkout", json={})
    assert response.status_code == 201, response.text
    assert response.json()["shipping_address"]["city"] == "Pune"


def test_cannot_add_more_than_stock():
    """Adding more units than are in stock returns 409 out_of_stock."""
    product, sku = setup_product(stock=1)
    shopper = make_client_for(CUSTOMER)
    response = shopper.post("/api/v1/cart/items", json={"product_id": product["product_id"], "sku": sku, "quantity": 2})
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "out_of_stock"


def test_no_overselling_when_stock_runs_out_before_checkout():
    """If another customer buys the last unit first, checkout fails and nothing changes."""
    product, sku = setup_product(stock=1)
    cart_service.add_item(CUSTOMER.customer_id, CartItemAdd(product_id=product["product_id"], sku=sku))
    cart_service.add_item(OTHER_CUSTOMER.customer_id, CartItemAdd(product_id=product["product_id"], sku=sku))

    first = make_client_for(OTHER_CUSTOMER).post("/api/v1/orders/checkout", json={"shipping_address": ADDRESS})
    assert first.status_code == 201

    second = make_client_for(CUSTOMER).post("/api/v1/orders/checkout", json={"shipping_address": ADDRESS})
    assert second.status_code == 409
    assert second.json()["error"]["code"] == "out_of_stock"
    assert len(cart_service.get_cart(CUSTOMER.customer_id).items) == 1
    assert make_client_for(CUSTOMER).get(f"/api/v1/inventory/{sku}").json()["quantity_available"] == 0


def test_transaction_blocks_race_after_stock_check(monkeypatch):
    """Even if stock drops after the stock check, the conditional transaction stops the order."""
    product, sku = setup_product(stock=1)
    cart_service.add_item(CUSTOMER.customer_id, CartItemAdd(product_id=product["product_id"], sku=sku))

    original_check = order_service.inventory_service.check_availability

    def check_then_sell_out(items):
        """Run the real check, then let someone else take the stock."""
        result = original_check(items)
        order_service.inventory_service.set_stock_level(sku, 0)
        return result

    monkeypatch.setattr(order_service.inventory_service, "check_availability", check_then_sell_out)
    try:
        order_service.checkout(CUSTOMER, CheckoutRequest(shipping_address=ADDRESS))
        raised = False
    except OutOfStockError:
        raised = True
    assert raised
    assert len(cart_service.get_cart(CUSTOMER.customer_id).items) == 1
    assert order_service.list_orders(CUSTOMER.customer_id).items == []


def test_empty_cart_cannot_checkout():
    """Checkout with an empty cart returns 400."""
    shopper = make_client_for(CUSTOMER)
    response = shopper.post("/api/v1/orders/checkout", json={"shipping_address": ADDRESS})
    assert response.status_code == 400


def test_cancel_order_returns_stock():
    """Cancelling a confirmed order puts its stock back, and a second cancel fails."""
    product, sku = setup_product(stock=2)
    shopper = make_client_for(CUSTOMER)
    shopper.post("/api/v1/cart/items", json={"product_id": product["product_id"], "sku": sku, "quantity": 2})
    order = shopper.post("/api/v1/orders/checkout", json={"shipping_address": ADDRESS}).json()
    assert shopper.get(f"/api/v1/inventory/{sku}").json()["quantity_available"] == 0

    cancelled = shopper.post(f"/api/v1/orders/{order['order_id']}/cancel")
    assert cancelled.status_code == 200
    assert cancelled.json()["order_status"] == "CANCELLED"
    assert shopper.get(f"/api/v1/inventory/{sku}").json()["quantity_available"] == 2
    assert shopper.post(f"/api/v1/orders/{order['order_id']}/cancel").status_code == 409


def test_admin_status_flow_and_customer_isolation():
    """Shipping goes through the shipping module; other customers cannot see the order."""
    product, sku = setup_product()
    shopper = make_client_for(CUSTOMER)
    shopper.post("/api/v1/cart/items", json={"product_id": product["product_id"], "sku": sku})
    order_id = shopper.post("/api/v1/orders/checkout", json={"shipping_address": ADDRESS}).json()["order_id"]

    assert make_client_for(OTHER_CUSTOMER).get(f"/api/v1/orders/{order_id}").status_code == 404

    admin = make_client_for(ADMIN)
    via_status_route = admin.patch(f"/api/v1/orders/admin/{order_id}/status", json={"status": "SHIPPED"})
    assert via_status_route.status_code == 409
    shipment = admin.post("/api/v1/shipping/shipments", json={"order_id": order_id})
    assert shipment.status_code == 201
    assert admin.get(f"/api/v1/orders/admin/{order_id}").json()["order_status"] == "SHIPPED"
    assert make_client_for(CUSTOMER).post(f"/api/v1/orders/{order_id}/cancel").status_code == 409


def test_stale_cart_writes_preserve_current_quantity(monkeypatch):
    product, sku = setup_product(stock=5)
    shopper = make_client_for(CUSTOMER)
    item = {"product_id": product["product_id"], "sku": sku, "quantity": 2}
    assert shopper.post("/api/v1/cart/items", json=item).status_code == 201

    for stale in (None, {"quantity": 1}):
        monkeypatch.setattr(cart_service.repository, "find_cart_item", lambda *_: stale)
        assert shopper.post("/api/v1/cart/items", json=item).status_code == 409
    assert shopper.patch(f"/api/v1/cart/items/{sku}", json={"quantity": 3}).status_code == 409
    assert shopper.get("/api/v1/cart").json()["items"][0]["quantity"] == 2
