"""Order checkout and lifecycle management service."""

from fastapi import HTTPException, status

from app.models.order import CheckoutRequest, Order, OrderItem, OrderStatus
from app.services.cart_service import clear_cart, get_cart_items
from app.services.pricing import build_price_breakdown
from app.services.product_service import get_product
from app.services.user_service import get_user
from app.storage import fixed_now, store


def get_order(order_id: str) -> Order:
    """Fetch an order by ID or raise 404."""
    order = store.orders.get(order_id)
    if order is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Order '{order_id}' not found.",
        )
    return order


def list_user_orders(user_id: str) -> list[Order]:
    """List all orders placed by a user in chronological ID order."""
    get_user(user_id)
    return sorted(
        (order for order in store.orders.values() if order.user_id == user_id),
        key=lambda o: o.id,
    )


def checkout_cart(user_id: str, payload: CheckoutRequest) -> Order:
    """Convert a user's cart into a confirmed order and decrement product stock."""
    user = get_user(user_id)
    items = get_cart_items(user_id)
    if not items:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot checkout an empty cart.",
        )

    address = payload.shipping_address.strip() or user.shipping_address
    if not address:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Shipping address is required for checkout.",
        )

    order_items: list[OrderItem] = []
    for item in items:
        product = get_product(item.product_id)
        if not product.active:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Product '{product.id}' is no longer active.",
            )
        if item.quantity > product.stock:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Insufficient stock for '{product.id}'.",
            )
        # Mutated item-by-item before checking remaining items (known non-atomic imperfection).
        store.products[product.id] = product.model_copy(
            update={"stock": product.stock - item.quantity}
        )
        order_items.append(
            OrderItem(
                product_id=item.product_id,
                sku=item.sku,
                name=item.name,
                unit_price=item.unit_price,
                quantity=item.quantity,
                line_total=item.line_total,
            )
        )

    breakdown = build_price_breakdown(
        items,
        shipping_method=payload.shipping_method,
        user_tier=user.tier,
    )
    order = Order(
        id=store.next_id("order"),
        user_id=user_id,
        items=order_items,
        status=OrderStatus.CONFIRMED,
        shipping_method=payload.shipping_method,
        shipping_address=address,
        subtotal=breakdown.subtotal,
        tax=breakdown.tax,
        shipping=breakdown.shipping,
        total=breakdown.total,
        currency=breakdown.currency,
        created_at=fixed_now(),
    )
    store.orders[order.id] = order
    clear_cart(user_id)
    return order


def cancel_order(order_id: str) -> Order:
    """Cancel a confirmed order and restock purchased items."""
    order = get_order(order_id)
    if order.status != OrderStatus.CONFIRMED:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Cannot cancel order in status '{order.status.value}'.",
        )
    for item in order.items:
        product = store.products.get(item.product_id)
        if product is not None:
            store.products[product.id] = product.model_copy(
                update={"stock": product.stock + item.quantity}
            )
    cancelled = order.model_copy(update={"status": OrderStatus.CANCELLED})
    store.orders[order_id] = cancelled
    return cancelled


def advance_order_status(order_id: str, next_status: OrderStatus) -> Order:
    """Transition an order along its fulfillment lifecycle."""
    order = get_order(order_id)
    allowed: dict[OrderStatus, set[OrderStatus]] = {
        OrderStatus.CONFIRMED: {OrderStatus.SHIPPED},
        OrderStatus.SHIPPED: {OrderStatus.DELIVERED},
        OrderStatus.DELIVERED: set(),
        OrderStatus.CANCELLED: set(),
    }
    if next_status not in allowed[order.status]:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid status transition from '{order.status.value}' to '{next_status.value}'.",
        )
    updated = order.model_copy(update={"status": next_status})
    store.orders[order_id] = updated
    return updated
