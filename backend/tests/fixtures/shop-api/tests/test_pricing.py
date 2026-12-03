"""Tests for pricing calculation and quote endpoint."""

from fastapi.testclient import TestClient

from app.models.cart import CartItem
from app.models.user import UserTier
from app.services.pricing import build_price_breakdown, calculate_shipping


def test_shipping_tiers_and_thresholds() -> None:
    """Shipping waives standard fee at >= $100 or for Plus/VIP tiers."""
    assert calculate_shipping(50.0, shipping_method="standard", user_tier=UserTier.STANDARD) == 9.99
    assert calculate_shipping(100.0, shipping_method="standard", user_tier=UserTier.STANDARD) == 0.0
    assert calculate_shipping(50.0, shipping_method="standard", user_tier=UserTier.PLUS) == 0.0
    assert calculate_shipping(50.0, shipping_method="express", user_tier=UserTier.PLUS) == 19.99
    assert calculate_shipping(50.0, shipping_method="express", user_tier=UserTier.VIP) == 0.0


def test_price_breakdown_computation() -> None:
    """Subtotal, 8% tax, shipping, and grand total sum accurately."""
    items = [
        CartItem(product_id="p1", sku="SKU-1", name="Item 1", unit_price=25.0, quantity=2),
    ]
    breakdown = build_price_breakdown(items, shipping_method="standard", user_tier=UserTier.STANDARD)
    assert breakdown.subtotal == 50.00
    assert breakdown.tax == 4.00
    assert breakdown.shipping == 9.99
    assert breakdown.total == 63.99


def test_pricing_quote_endpoint(client: TestClient) -> None:
    """GET /pricing/quote/{user_id} reflects selected shipping method."""
    client.post("/cart/user-0001/items", json={"product_id": "prod-0001", "quantity": 1})
    std_resp = client.get("/pricing/quote/user-0001", params={"shipping_method": "standard"})
    exp_resp = client.get("/pricing/quote/user-0001", params={"shipping_method": "express"})

    assert std_resp.status_code == 200
    assert exp_resp.status_code == 200
    assert std_resp.json()["shipping"] == 9.99
    assert exp_resp.json()["shipping"] == 19.99
