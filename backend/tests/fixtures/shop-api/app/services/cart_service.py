"""Shopping cart operations for Shop API."""

from fastapi import HTTPException, status

from app.models.cart import CartItem, CartItemCreate, CartItemUpdate, CartSummary
from app.services.pricing import build_price_breakdown
from app.services.product_service import get_product
from app.services.user_service import get_user
from app.storage import store


def get_cart_items(user_id: str) -> list[CartItem]:
    """Return sorted cart items for a valid user."""
    get_user(user_id)
    user_cart = store.carts.get(user_id, {})
    return [user_cart[pid] for pid in sorted(user_cart.keys())]


def get_cart_summary(user_id: str, *, shipping_method: str = "standard") -> CartSummary:
    """Return expanded cart summary including pricing breakdown."""
    user = get_user(user_id)
    items = get_cart_items(user_id)
    breakdown = build_price_breakdown(
        items,
        shipping_method=shipping_method,
        user_tier=user.tier,
    )
    return CartSummary(
        user_id=user_id,
        items=items,
        item_count=sum(item.quantity for item in items),
        subtotal=breakdown.subtotal,
        tax=breakdown.tax,
        shipping=breakdown.shipping,
        total=breakdown.total,
        currency=breakdown.currency,
    )


def add_item_to_cart(user_id: str, payload: CartItemCreate) -> CartSummary:
    """Add a product to the user's cart or increment existing line quantity."""
    get_user(user_id)
    product = get_product(payload.product_id)
    if not product.active:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Product '{product.id}' is not active.",
        )

    user_cart = store.carts.setdefault(user_id, {})
    existing = user_cart.get(product.id)
    new_qty = (existing.quantity if existing else 0) + payload.quantity

    if new_qty > product.stock:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Requested quantity ({new_qty}) exceeds available stock ({product.stock}).",
        )

    user_cart[product.id] = CartItem(
        product_id=product.id,
        sku=product.sku,
        name=product.name,
        unit_price=product.price,
        quantity=new_qty,
    )
    return get_cart_summary(user_id)


def update_cart_item(user_id: str, product_id: str, payload: CartItemUpdate) -> CartSummary:
    """Set exact quantity for a product in the user's cart, removing if zero."""
    get_user(user_id)
    user_cart = store.carts.get(user_id, {})
    if product_id not in user_cart:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Product '{product_id}' is not in cart.",
        )

    if payload.quantity == 0:
        del user_cart[product_id]
        return get_cart_summary(user_id)

    product = get_product(product_id)
    if payload.quantity > product.stock:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Requested quantity ({payload.quantity}) exceeds available stock ({product.stock}).",
        )

    user_cart[product_id] = user_cart[product_id].model_copy(
        update={"quantity": payload.quantity, "unit_price": product.price}
    )
    return get_cart_summary(user_id)


def remove_cart_item(user_id: str, product_id: str) -> CartSummary:
    """Delete a product line item from the user's cart."""
    get_user(user_id)
    user_cart = store.carts.get(user_id, {})
    if product_id not in user_cart:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Product '{product_id}' is not in cart.",
        )
    del user_cart[product_id]
    return get_cart_summary(user_id)


def clear_cart(user_id: str) -> None:
    """Empty all items from a user's cart."""
    get_user(user_id)
    store.carts.pop(user_id, None)
