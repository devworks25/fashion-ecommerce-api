"""Tests for categories, products, filtering and search."""

from tests.conftest import create_sample_product


def test_create_category_builds_slug(admin_client):
    """A category without a slug gets one from its name, and slugs are unique."""
    response = admin_client.post("/api/v1/categories", json={"name": "Women's Ethnic Wear"})
    assert response.status_code == 201
    assert response.json()["slug"] == "womens-ethnic-wear"

    duplicate = admin_client.post("/api/v1/categories", json={"name": "Other", "slug": "womens-ethnic-wear"})
    assert duplicate.status_code == 409


def test_create_product_creates_stock_per_variant(admin_client):
    """Creating a product also creates one stock record per SKU."""
    product = create_sample_product(admin_client, stock=7)
    assert product["sizes"] == ["M", "L"]
    assert product["colors"] == ["White"]

    stock = admin_client.get(f"/api/v1/inventory/product/{product['product_id']}").json()
    assert len(stock) == 2
    for record in stock:
        assert record["quantity_available"] == 7


def test_filter_by_category_size_color_and_sort_by_price(admin_client):
    """Products can be filtered by size and color and sorted by price within a category."""
    cheap = create_sample_product(admin_client, price=999.0)
    expensive = create_sample_product(admin_client, price=2999.0)
    category_id = cheap["category_id"]

    ascending = admin_client.get("/api/v1/products", params={"category_id": category_id}).json()["items"]
    assert [item["product_id"] for item in ascending] == [cheap["product_id"], expensive["product_id"]]

    descending = admin_client.get(
        "/api/v1/products", params={"category_id": category_id, "sort_direction": "desc"}
    ).json()["items"]
    assert descending[0]["product_id"] == expensive["product_id"]

    in_range = admin_client.get(
        "/api/v1/products", params={"category_id": category_id, "min_price": 1000, "max_price": 5000}
    ).json()["items"]
    assert [item["product_id"] for item in in_range] == [expensive["product_id"]]

    size_m = admin_client.get("/api/v1/products", params={"size": "m", "color": "white"}).json()["items"]
    assert len(size_m) == 2
    size_xl = admin_client.get("/api/v1/products", params={"size": "XL"}).json()["items"]
    assert size_xl == []


def test_search_and_pagination(admin_client):
    """Text search finds products, and limit/next_token page through results."""
    for price in [500.0, 600.0, 700.0]:
        create_sample_product(admin_client, price=price)

    found = admin_client.get("/api/v1/products", params={"search": "OXFORD"}).json()["items"]
    assert len(found) == 3

    first_page = admin_client.get("/api/v1/products", params={"limit": 2}).json()
    assert len(first_page["items"]) == 2
    assert first_page["next_token"]
    second_page = admin_client.get(
        "/api/v1/products", params={"limit": 2, "next_token": first_page["next_token"]}
    ).json()
    assert len(second_page["items"]) == 1


def test_update_hide_and_delete_product(admin_client, client):
    """Hidden products disappear from listings, and delete removes the stock rows."""
    product = create_sample_product(admin_client)
    product_id = product["product_id"]

    updated = admin_client.patch(f"/api/v1/products/{product_id}", json={"price": 1299.0, "is_active": False})
    assert updated.status_code == 200
    assert updated.json()["price"] == 1299.0
    assert client.get("/api/v1/products").json()["items"] == []

    assert admin_client.delete(f"/api/v1/products/{product_id}").status_code == 204
    assert client.get(f"/api/v1/products/{product_id}").status_code == 404
    assert client.get(f"/api/v1/inventory/{product['variants'][0]['sku']}").status_code == 404


def test_duplicate_sku_is_rejected(admin_client):
    """A SKU can belong to only one product."""
    product = create_sample_product(admin_client)
    response = admin_client.post(
        "/api/v1/products",
        json={
            "name": "Copy",
            "category_id": product["category_id"],
            "price": 100.0,
            "variants": [{"size": "M", "color": "Red", "sku": product["variants"][0]["sku"]}],
        },
    )
    assert response.status_code == 409


def test_add_variant(admin_client):
    """A new size can be added to an existing product with its own stock."""
    product = create_sample_product(admin_client)
    response = admin_client.post(
        f"/api/v1/products/{product['product_id']}/variants",
        json={"size": "XL", "color": "White", "initial_stock": 3},
    )
    assert response.status_code == 201
    assert "XL" in response.json()["sizes"]

    again = admin_client.post(
        f"/api/v1/products/{product['product_id']}/variants",
        json={"size": "xl", "color": "white"},
    )
    assert again.status_code == 409


def test_category_with_products_cannot_be_deleted(admin_client):
    """Deleting a category that still has products returns 409."""
    product = create_sample_product(admin_client)
    response = admin_client.delete(f"/api/v1/categories/{product['category_id']}")
    assert response.status_code == 409
