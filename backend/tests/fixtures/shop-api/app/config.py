"""Static configuration constants for Shop API."""

from dataclasses import dataclass


@dataclass(frozen=True)
class ShopConfig:
    """Pricing and operational defaults."""

    default_tax_rate: float = 0.08
    free_shipping_threshold: float = 100.0
    standard_shipping_fee: float = 9.99
    express_shipping_fee: float = 19.99
    currency: str = "USD"


CONFIG = ShopConfig()
