"""Order checkout and fulfillment REST endpoints."""

from fastapi import APIRouter, status
from pydantic import BaseModel

from app.models.order import CheckoutRequest, Order, OrderStatus
from app.services import order_service

router = APIRouter(tags=["orders"])


class OrderStatusUpdate(BaseModel):
    """Payload to advance order fulfillment status."""

    status: OrderStatus


@router.post("/orders/{user_id}/checkout", response_model=Order, status_code=status.HTTP_201_CREATED)
def checkout_endpoint(user_id: str, payload: CheckoutRequest) -> Order:
    """Create a confirmed order from the user's cart."""
    return order_service.checkout_cart(user_id, payload)


@router.get("/orders/{order_id}", response_model=Order)
def get_order_endpoint(order_id: str) -> Order:
    """Fetch an order by ID."""
    return order_service.get_order(order_id)


@router.get("/users/{user_id}/orders", response_model=list[Order])
def list_user_orders_endpoint(user_id: str) -> list[Order]:
    """List all orders for a given user."""
    return order_service.list_user_orders(user_id)


@router.post("/orders/{order_id}/cancel", response_model=Order)
def cancel_order_endpoint(order_id: str) -> Order:
    """Cancel a confirmed order and restore stock."""
    return order_service.cancel_order(order_id)


@router.patch("/orders/{order_id}/status", response_model=Order)
def advance_order_status_endpoint(order_id: str, payload: OrderStatusUpdate) -> Order:
    """Transition order fulfillment status."""
    return order_service.advance_order_status(order_id, payload.status)
