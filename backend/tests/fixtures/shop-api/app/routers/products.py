"""Product catalog REST endpoints."""

from typing import Optional
from fastapi import APIRouter, Query, status

from app.models.product import Product, ProductCreate, ProductUpdate
from app.services import product_service

router = APIRouter(prefix="/products", tags=["products"])


@router.get("", response_model=list[Product])
def list_products_endpoint(
    category: Optional[str] = Query(default=None),
    q: Optional[str] = Query(default=None),
    active_only: bool = Query(default=True),
) -> list[Product]:
    """List catalog products with optional category and text filters."""
    return product_service.list_products(category=category, query=q, active_only=active_only)


@router.post("", response_model=Product, status_code=status.HTTP_201_CREATED)
def create_product_endpoint(payload: ProductCreate) -> Product:
    """Create a new product."""
    return product_service.create_product(payload)


@router.get("/{product_id}", response_model=Product)
def get_product_endpoint(product_id: str) -> Product:
    """Fetch a product by ID."""
    return product_service.get_product(product_id)


@router.patch("/{product_id}", response_model=Product)
def update_product_endpoint(product_id: str, payload: ProductUpdate) -> Product:
    """Update product fields."""
    return product_service.update_product(product_id, payload)


@router.delete("/{product_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_product_endpoint(product_id: str) -> None:
    """Delete a product from the catalog."""
    product_service.delete_product(product_id)
