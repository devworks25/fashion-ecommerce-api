"""Tests for store rules kept in the store_config table."""

from app.store_config import service as store_config_service
from tests.conftest import ADMIN, CUSTOMER, create_sample_product, make_client_for


def test_defaults_are_used_until_rules_are_saved(client):
    """Before anything is saved, built-in defaults with version 0 are returned."""
    rules = client.get("/api/v1/store-config").json()
    assert rules["version"] == 0
    assert rules["currency"] == "INR"
    assert rules["shipping_fee"] == 99.0


def test_admin_update_changes_fees_right_away(client):
    """New fees apply to quotes immediately after an admin saves them."""
    admin = make_client_for(ADMIN)
    response = admin.patch(
        "/api/v1/store-config",
        json={"shipping_fee": 49.0, "express_shipping_fee": 149.0, "free_shipping_threshold": 999.0},
    )
    assert response.status_code == 200
    saved = response.json()
    assert saved["version"] == 1
    assert saved["updated_by"] == ADMIN.customer_id

    quote = client.get("/api/v1/shipping/quote", params={"subtotal": 500}).json()
    fees = {option["method"]: option["fee"] for option in quote["options"]}
    assert fees == {"STANDARD": 49.0, "EXPRESS": 149.0}
    assert quote["free_shipping_threshold"] == 999.0


def test_rules_are_stored_in_dynamodb():
    """Saved rules survive a cache reset because they come from the table."""
    make_client_for(ADMIN).patch("/api/v1/store-config", json={"default_carrier": "Speedy Couriers"})
    store_config_service.rules_cache.clear()
    assert store_config_service.get_store_rules().default_carrier == "Speedy Couriers"


def test_checkout_uses_saved_rules():
    """Checkout charges the fee from the store_config table."""
    make_client_for(ADMIN).patch("/api/v1/store-config", json={"shipping_fee": 25.0})
    product = create_sample_product(make_client_for(ADMIN), price=500.0)
    shopper = make_client_for(CUSTOMER)
    shopper.post("/api/v1/cart/items", json={"product_id": product["product_id"], "sku": product["variants"][0]["sku"]})
    order = shopper.post(
        "/api/v1/orders/checkout",
        json={"shipping_address": {
            "full_name": "Riya Patel",
            "phone": "+91 98765 00000",
            "line1": "12 MG Road",
            "city": "Pune",
            "state": "Maharashtra",
            "postal_code": "411001",
        }},
    ).json()
    assert order["shipping_fee"] == 25.0


def test_cart_limit_comes_from_rules():
    """max_cart_lines limits how many different items a cart can hold."""
    admin = make_client_for(ADMIN)
    admin.patch("/api/v1/store-config", json={"max_cart_lines": 1})
    product = create_sample_product(admin)
    shopper = make_client_for(CUSTOMER)
    first = {"product_id": product["product_id"], "sku": product["variants"][0]["sku"]}
    second = {"product_id": product["product_id"], "sku": product["variants"][1]["sku"]}
    assert shopper.post("/api/v1/cart/items", json=first).status_code == 201
    assert shopper.post("/api/v1/cart/items", json=second).status_code == 400


def test_only_admins_can_change_rules():
    """Customers get 403 on update."""
    response = make_client_for(CUSTOMER).patch("/api/v1/store-config", json={"shipping_fee": 0})
    assert response.status_code == 403


def test_invalid_rules_are_rejected():
    """Rules are checked together: express cannot be slower than standard, cart limit max 49."""
    admin = make_client_for(ADMIN)
    slower_express = admin.patch("/api/v1/store-config", json={"express_delivery_days": 9})
    assert slower_express.status_code == 400
    too_many_lines = admin.patch("/api/v1/store-config", json={"max_cart_lines": 80})
    assert too_many_lines.status_code == 422


def test_stale_version_is_rejected():
    """expected_version protects against overwriting another admin's change."""
    admin = make_client_for(ADMIN)
    admin.patch("/api/v1/store-config", json={"shipping_fee": 60.0})
    stale = admin.patch("/api/v1/store-config", json={"shipping_fee": 70.0, "expected_version": 0})
    assert stale.status_code == 409
    fresh = admin.patch("/api/v1/store-config", json={"shipping_fee": 70.0, "expected_version": 1})
    assert fresh.status_code == 200
    assert fresh.json()["version"] == 2
