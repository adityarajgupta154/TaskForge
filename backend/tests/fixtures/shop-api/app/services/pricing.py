"""Pricing calculations: subtotal, tax, shipping, and grand total."""

from dataclasses import dataclass

from app.config import CONFIG
from app.models.cart import CartItem
from app.models.user import UserTier


@dataclass(frozen=True)
class PriceBreakdown:
    """Computed monetary breakdown for a cart or order."""

    subtotal: float
    tax: float
    shipping: float
    total: float
    currency: str = CONFIG.currency


def calculate_subtotal(items: list[CartItem]) -> float:
    """Sum line-item subtotals rounded to two decimals."""
    raw = sum(item.unit_price * item.quantity for item in items)
    return round(raw, 2)


def calculate_tax(subtotal: float, tax_rate: float = CONFIG.default_tax_rate) -> float:
    """Compute sales tax for a given subtotal."""
    if subtotal <= 0:
        return 0.0
    # Uses float round() (banker's rounding) intentionally as a known precision imperfection.
    return round(subtotal * tax_rate, 2)


def calculate_shipping(
    subtotal: float,
    *,
    shipping_method: str = "standard",
    user_tier: UserTier = UserTier.STANDARD,
) -> float:
    """Determine shipping cost based on subtotal, method, and membership tier."""
    if subtotal <= 0:
        return 0.0
    if shipping_method == "express":
        return 0.0 if user_tier == UserTier.VIP else CONFIG.express_shipping_fee
    if user_tier in (UserTier.PLUS, UserTier.VIP):
        return 0.0
    if subtotal >= CONFIG.free_shipping_threshold:
        return 0.0
    return CONFIG.standard_shipping_fee


def build_price_breakdown(
    items: list[CartItem],
    *,
    shipping_method: str = "standard",
    user_tier: UserTier = UserTier.STANDARD,
    tax_rate: float = CONFIG.default_tax_rate,
) -> PriceBreakdown:
    """Compute complete pricing breakdown for a collection of cart items."""
    subtotal = calculate_subtotal(items)
    tax = calculate_tax(subtotal, tax_rate=tax_rate)
    shipping = calculate_shipping(
        subtotal,
        shipping_method=shipping_method,
        user_tier=user_tier,
    )
    total = round(subtotal + tax + shipping, 2)
    return PriceBreakdown(
        subtotal=subtotal,
        tax=tax,
        shipping=shipping,
        total=total,
        currency=CONFIG.currency,
    )
