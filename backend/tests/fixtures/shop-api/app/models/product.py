"""Product domain schemas."""

from datetime import datetime
from typing import Optional
from pydantic import BaseModel, Field


class ProductCreate(BaseModel):
    """Payload for creating a new product in the catalog."""

    sku: str = Field(min_length=2, max_length=40)
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=500)
    category: str = Field(min_length=1, max_length=60)
    price: float
    stock: int = 0
    active: bool = True


class ProductUpdate(BaseModel):
    """Partial update payload for a product."""

    name: Optional[str] = Field(default=None, min_length=1, max_length=120)
    description: Optional[str] = Field(default=None, max_length=500)
    category: Optional[str] = Field(default=None, min_length=1, max_length=60)
    price: Optional[float] = None
    stock: Optional[int] = None
    active: Optional[bool] = None


class Product(BaseModel):
    """Stored catalog product record."""

    id: str
    sku: str
    name: str
    description: str
    category: str
    price: float
    stock: int
    active: bool
    created_at: datetime
