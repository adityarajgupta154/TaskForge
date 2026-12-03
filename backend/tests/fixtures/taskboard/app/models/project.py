"""Project schemas."""

from typing import Optional
from pydantic import BaseModel, Field


class ProjectCreate(BaseModel):
    """Payload to create a project board."""

    id: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=120)
    key: str = Field(min_length=2, max_length=12)
    description: str = ""
    owner_id: Optional[str] = None


class ProjectUpdate(BaseModel):
    """Payload to update project metadata."""

    name: Optional[str] = Field(default=None, min_length=1, max_length=120)
    description: Optional[str] = None
    archived: Optional[bool] = None


class Project(BaseModel):
    """Stored project board record."""

    id: str
    name: str
    key: str
    description: str = ""
    owner_id: Optional[str] = None
    archived: bool = False
