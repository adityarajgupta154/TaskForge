"""Shopping cart REST endpoints."""

from fastapi import APIRouter, Query

from app.models.cart import CartItemCreate, CartItemUpdate, CartSummary
from app.services import cart_service

router = APIRouter(prefix="/cart", tags=["cart"])


@router.get("/{user_id}", response_model=CartSummary)
def get_cart_endpoint(
    user_id: str,
    shipping_method: str = Query(default="standard", pattern="^(standard|express)$"),
) -> CartSummary:
    """Retrieve a user's cart with pricing breakdown."""
    return cart_service.get_cart_summary(user_id, shipping_method=shipping_method)


@router.post("/{user_id}/items", response_model=CartSummary)
def add_cart_item_endpoint(user_id: str, payload: CartItemCreate) -> CartSummary:
    """Add an item to a user's cart."""
    return cart_service.add_item_to_cart(user_id, payload)


@router.patch("/{user_id}/items/{product_id}", response_model=CartSummary)
def update_cart_item_endpoint(
    user_id: str,
    product_id: str,
    payload: CartItemUpdate,
) -> CartSummary:
    """Update item quantity in a user's cart."""
    return cart_service.update_cart_item(user_id, product_id, payload)


@router.delete("/{user_id}/items/{product_id}", response_model=CartSummary)
def remove_cart_item_endpoint(user_id: str, product_id: str) -> CartSummary:
    """Remove an item from a user's cart."""
    return cart_service.remove_cart_item(user_id, product_id)


@router.delete("/{user_id}", status_code=204)
def clear_cart_endpoint(user_id: str) -> None:
    """Clear all items from a user's cart."""
    cart_service.clear_cart(user_id)
