"""Member / assignee schemas."""

from pydantic import BaseModel, Field


class MemberCreate(BaseModel):
    """Payload to register a team member."""

    id: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=120)
    email: str = Field(min_length=3, max_length=160)
    role: str = Field(default="engineer")
    weekly_capacity_hours: int = Field(default=40, ge=1, le=80)


class Member(BaseModel):
    """Stored team member record."""

    id: str
    name: str
    email: str
    role: str = "engineer"
    weekly_capacity_hours: int = 40
    active: bool = True


class MemberWorkload(BaseModel):
    """Computed workload summary for a team member."""

    member_id: str
    open_tasks: int
    in_progress_tasks: int
    completed_tasks: int
    allocated_hours: int
    weekly_capacity_hours: int
    utilization_pct: float
