"""Customer account service."""

from fastapi import HTTPException, status

from app.models.user import User, UserCreate, UserUpdate
from app.storage import fixed_now, store


def list_users() -> list[User]:
    """Return all registered users sorted by ID."""
    return sorted(store.users.values(), key=lambda u: u.id)


def get_user(user_id: str) -> User:
    """Fetch a user by ID or raise 404."""
    user = store.users.get(user_id)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"User '{user_id}' not found.",
        )
    return user


def create_user(payload: UserCreate) -> User:
    """Register a new customer account with unique email validation."""
    email_norm = payload.email.strip().lower()
    if "@" not in email_norm:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="A valid email address is required.",
        )
    for existing in store.users.values():
        if existing.email.lower() == email_norm:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Email '{email_norm}' is already registered.",
            )
    user = User(
        id=store.next_id("user"),
        email=email_norm,
        full_name=payload.full_name.strip(),
        tier=payload.tier,
        shipping_address=payload.shipping_address.strip(),
        created_at=fixed_now(),
    )
    store.users[user.id] = user
    return user


def update_user(user_id: str, payload: UserUpdate) -> User:
    """Update customer profile attributes."""
    user = get_user(user_id)
    updates = payload.model_dump(exclude_unset=True)
    updated = user.model_copy(update=updates)
    store.users[user_id] = updated
    return updated
