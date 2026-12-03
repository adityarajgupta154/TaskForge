"""Tests for shopping cart operations."""

from fastapi.testclient import TestClient


def test_add_merge_and_update_cart_items(client: TestClient) -> None:
    """Adding same product merges quantities and updates pricing."""
    resp1 = client.post(
        "/cart/user-0001/items",
        json={"product_id": "prod-0002", "quantity": 1},
    )
    assert resp1.status_code == 200
    assert resp1.json()["subtotal"] == 45.00

    resp2 = client.post(
        "/cart/user-0001/items",
        json={"product_id": "prod-0002", "quantity": 2},
    )
    assert resp2.status_code == 200
    summary = resp2.json()
    assert summary["item_count"] == 3
    assert summary["subtotal"] == 135.00
    assert summary["shipping"] == 0.0  # free shipping above $100

    upd = client.patch(
        "/cart/user-0001/items/prod-0002",
        json={"quantity": 1},
    )
    assert upd.status_code == 200
    assert upd.json()["subtotal"] == 45.00
    assert upd.json()["shipping"] == 9.99


def test_remove_and_clear_cart(client: TestClient) -> None:
    """Setting quantity=0 or deleting removes line items cleanly."""
    client.post("/cart/user-0001/items", json={"product_id": "prod-0003", "quantity": 2})
    client.post("/cart/user-0001/items", json={"product_id": "prod-0004", "quantity": 1})

    rem = client.delete("/cart/user-0001/items/prod-0003")
    assert rem.status_code == 200
    assert len(rem.json()["items"]) == 1

    clr = client.delete("/cart/user-0001")
    assert clr.status_code == 204
    empty = client.get("/cart/user-0001")
    assert empty.status_code == 200
    assert empty.json()["items"] == []
    assert empty.json()["total"] == 0.0


def test_add_exceeding_stock_or_inactive_product_fails(client: TestClient) -> None:
    """Exceeding available stock or adding inactive product returns 400."""
    over = client.post(
        "/cart/user-0001/items",
        json={"product_id": "prod-0001", "quantity": 999},
    )
    assert over.status_code == 400

    client.patch("/products/prod-0004", json={"active": False})
    inactive = client.post(
        "/cart/user-0001/items",
        json={"product_id": "prod-0004", "quantity": 1},
    )
    assert inactive.status_code == 400
