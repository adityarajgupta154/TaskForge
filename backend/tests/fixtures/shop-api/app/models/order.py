"""Order domain schemas."""

from datetime import datetime
from enum import Enum
from pydantic import BaseModel, Field


class OrderStatus(str, Enum):
    """Lifecycle states of a customer order."""

    CONFIRMED = "confirmed"
    SHIPPED = "shipped"
    DELIVERED = "delivered"
    CANCELLED = "cancelled"


class OrderItem(BaseModel):
    """Immutable snapshot of a purchased product line item."""

    product_id: str
    sku: str
    name: str
    unit_price: float
    quantity: int
    line_total: float


class CheckoutRequest(BaseModel):
    """Options supplied when converting a cart into an order."""

    shipping_method: str = Field(default="standard", pattern="^(standard|express)$")
    shipping_address: str = Field(default="", max_length=300)


class Order(BaseModel):
    """Completed order record."""

    id: str
    user_id: str
    items: list[OrderItem]
    status: OrderStatus
    shipping_method: str
    shipping_address: str
    subtotal: float
    tax: float
    shipping: float
    total: float
    currency: str
    created_at: datetime
