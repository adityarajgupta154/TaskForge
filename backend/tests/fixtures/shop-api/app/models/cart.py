"""Shopping cart domain schemas."""

from pydantic import BaseModel


class CartItemCreate(BaseModel):
    """Payload to add a product to a user's cart."""

    product_id: str
    quantity: int = 1


class CartItemUpdate(BaseModel):
    """Payload to update an existing cart line item quantity."""

    quantity: int


class CartItem(BaseModel):
    """Line item stored inside a user's shopping cart."""

    product_id: str
    sku: str
    name: str
    unit_price: float
    quantity: int

    @property
    def line_total(self) -> float:
        """Compute rounded line-item total."""
        return round(self.unit_price * self.quantity, 2)


class CartSummary(BaseModel):
    """Expanded cart view including computed pricing breakdown."""

    user_id: str
    items: list[CartItem]
    item_count: int
    subtotal: float
    tax: float
    shipping: float
    total: float
    currency: str
