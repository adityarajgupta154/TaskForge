"""User account REST endpoints."""

from fastapi import APIRouter, status

from app.models.user import User, UserCreate, UserUpdate
from app.services import user_service

router = APIRouter(prefix="/users", tags=["users"])


@router.get("", response_model=list[User])
def list_users_endpoint() -> list[User]:
    """List all registered users."""
    return user_service.list_users()


@router.post("", response_model=User, status_code=status.HTTP_201_CREATED)
def create_user_endpoint(payload: UserCreate) -> User:
    """Register a new customer account."""
    return user_service.create_user(payload)


@router.get("/{user_id}", response_model=User)
def get_user_endpoint(user_id: str) -> User:
    """Retrieve a user profile."""
    return user_service.get_user(user_id)


@router.patch("/{user_id}", response_model=User)
def update_user_endpoint(user_id: str, payload: UserUpdate) -> User:
    """Update a user profile."""
    return user_service.update_user(user_id, payload)
