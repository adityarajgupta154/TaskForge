"""Tests for product catalog endpoints and service logic."""

from fastapi.testclient import TestClient


def test_health_endpoint(client: TestClient) -> None:
    """Health endpoint responds with ok status."""
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok", "service": "shop-api"}


def test_list_and_filter_products(client: TestClient) -> None:
    """List products supports category and text search filters."""
    all_resp = client.get("/products")
    assert all_resp.status_code == 200
    assert len(all_resp.json()) == 4

    elec_resp = client.get("/products", params={"category": "electronics"})
    assert elec_resp.status_code == 200
    assert len(elec_resp.json()) == 2

    search_resp = client.get("/products", params={"q": "mug"})
    assert search_resp.status_code == 200
    assert [p["sku"] for p in search_resp.json()] == ["MG-CER-03"]


def test_create_update_and_delete_product(client: TestClient) -> None:
    """Full CRUD lifecycle works and rejects duplicate SKUs."""
    create_resp = client.post(
        "/products",
        json={
            "sku": "LP-STND-05",
            "name": "Aluminum Laptop Stand",
            "description": "Adjustable desk stand",
            "category": "accessories",
            "price": 39.95,
            "stock": 15,
        },
    )
    assert create_resp.status_code == 201
    created = create_resp.json()
    assert created["sku"] == "LP-STND-05"

    dup_resp = client.post(
        "/products",
        json={
            "sku": "lp-stnd-05",
            "name": "Duplicate Stand",
            "category": "accessories",
            "price": 20.0,
            "stock": 5,
        },
    )
    assert dup_resp.status_code == 409

    patch_resp = client.patch(f"/products/{created['id']}", json={"price": 42.50, "stock": 12})
    assert patch_resp.status_code == 200
    assert patch_resp.json()["price"] == 42.50
    assert patch_resp.json()["stock"] == 12

    del_resp = client.delete(f"/products/{created['id']}")
    assert del_resp.status_code == 204
    assert client.get(f"/products/{created['id']}").status_code == 404
