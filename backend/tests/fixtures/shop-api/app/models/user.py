"""User domain schemas."""

from datetime import datetime
from enum import Enum
from typing import Optional
from pydantic import BaseModel, Field


class UserTier(str, Enum):
    """Membership tier controlling default shipping perks."""

    STANDARD = "standard"
    PLUS = "plus"
    VIP = "vip"


class UserCreate(BaseModel):
    """Payload to register a customer account."""

    email: str = Field(min_length=3, max_length=160)
    full_name: str = Field(min_length=1, max_length=120)
    tier: UserTier = UserTier.STANDARD
    shipping_address: str = Field(default="", max_length=300)


class UserUpdate(BaseModel):
    """Partial update payload for a customer profile."""

    full_name: Optional[str] = Field(default=None, min_length=1, max_length=120)
    tier: Optional[UserTier] = None
    shipping_address: Optional[str] = Field(default=None, max_length=300)


class User(BaseModel):
    """Stored customer account."""

    id: str
    email: str
    full_name: str
    tier: UserTier
    shipping_address: str
    created_at: datetime
