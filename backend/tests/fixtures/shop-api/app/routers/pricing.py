"""Pricing quote endpoints."""

from fastapi import APIRouter, Query
from pydantic import BaseModel

from app.services.cart_service import get_cart_items
from app.services.pricing import build_price_breakdown
from app.services.user_service import get_user

router = APIRouter(prefix="/pricing", tags=["pricing"])


class PricingQuoteResponse(BaseModel):
    """Serialized pricing breakdown response."""

    user_id: str
    shipping_method: str
    subtotal: float
    tax: float
    shipping: float
    total: float
    currency: str


@router.get("/quote/{user_id}", response_model=PricingQuoteResponse)
def quote_cart_endpoint(
    user_id: str,
    shipping_method: str = Query(default="standard", pattern="^(standard|express)$"),
) -> PricingQuoteResponse:
    """Calculate a live pricing quote for a user's current cart."""
    user = get_user(user_id)
    items = get_cart_items(user_id)
    breakdown = build_price_breakdown(
        items,
        shipping_method=shipping_method,
        user_tier=user.tier,
    )
    return PricingQuoteResponse(
        user_id=user_id,
        shipping_method=shipping_method,
        subtotal=breakdown.subtotal,
        tax=breakdown.tax,
        shipping=breakdown.shipping,
        total=breakdown.total,
        currency=breakdown.currency,
    )
