"""Tests for order checkout, cancellation, and status transitions."""

from fastapi.testclient import TestClient


def test_checkout_creates_order_clears_cart_and_decrements_stock(client: TestClient) -> None:
    """Checkout produces confirmed order, clears cart, and decrements stock."""
    client.post("/cart/user-0001/items", json={"product_id": "prod-0001", "quantity": 2})

    checkout = client.post(
        "/orders/user-0001/checkout",
        json={"shipping_method": "standard"},
    )
    assert checkout.status_code == 201
    order = checkout.json()
    assert order["status"] == "confirmed"
    assert order["subtotal"] == 178.00
    assert order["shipping"] == 0.0
    assert order["tax"] == 14.24
    assert order["total"] == 192.24

    # Cart should now be empty
    cart = client.get("/cart/user-0001").json()
    assert cart["items"] == []

    # Stock should drop from 25 to 23
    product = client.get("/products/prod-0001").json()
    assert product["stock"] == 23

    # Order appears in user's history
    history = client.get("/users/user-0001/orders").json()
    assert len(history) == 1
    assert history[0]["id"] == order["id"]


def test_empty_cart_checkout_rejected(client: TestClient) -> None:
    """Checkout fails with 400 when cart is empty."""
    resp = client.post("/orders/user-0001/checkout", json={"shipping_method": "standard"})
    assert resp.status_code == 400


def test_cancel_order_restores_stock_and_blocks_shipping(client: TestClient) -> None:
    """Cancelling a confirmed order restocks items and blocks further transitions."""
    client.post("/cart/user-0001/items", json={"product_id": "prod-0002", "quantity": 3})
    order = client.post("/orders/user-0001/checkout", json={}).json()

    assert client.get("/products/prod-0002").json()["stock"] == 37

    cancel = client.post(f"/orders/{order['id']}/cancel")
    assert cancel.status_code == 200
    assert cancel.json()["status"] == "cancelled"
    assert client.get("/products/prod-0002").json()["stock"] == 40

    ship = client.patch(f"/orders/{order['id']}/status", json={"status": "shipped"})
    assert ship.status_code == 400


def test_order_status_lifecycle(client: TestClient) -> None:
    """Confirmed -> shipped -> delivered transitions succeed while skipping fails."""
    client.post("/cart/user-0001/items", json={"product_id": "prod-0004", "quantity": 1})
    order = client.post("/orders/user-0001/checkout", json={}).json()

    bad = client.patch(f"/orders/{order['id']}/status", json={"status": "delivered"})
    assert bad.status_code == 400

    shipped = client.patch(f"/orders/{order['id']}/status", json={"status": "shipped"})
    assert shipped.status_code == 200
    assert shipped.json()["status"] == "shipped"

    delivered = client.patch(f"/orders/{order['id']}/status", json={"status": "delivered"})
    assert delivered.status_code == 200
    assert delivered.json()["status"] == "delivered"
