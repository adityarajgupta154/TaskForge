"""Team member creation, lookup, and workload calculation services."""

from fastapi import HTTPException, status

from app.models.member import Member, MemberCreate, MemberWorkload
from app.models.task import TaskStatus
from app.storage import store


def create_member(payload: MemberCreate) -> Member:
    """Register a new team member with unique ID and case-insensitive email."""
    if payload.id in store.members:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Member '{payload.id}' already exists.",
        )
    norm_email = payload.email.strip().lower()
    if any(m.email.lower() == norm_email for m in store.members.values()):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Email '{norm_email}' is already registered.",
        )
    member = Member(
        id=payload.id.strip(),
        name=payload.name.strip(),
        email=norm_email,
        role=payload.role.strip() or "engineer",
        weekly_capacity_hours=payload.weekly_capacity_hours,
    )
    store.members[member.id] = member
    return member


def get_member(member_id: str) -> Member:
    """Fetch a registered member by ID or raise 404."""
    member = store.members.get(member_id)
    if member is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Member '{member_id}' not found.",
        )
    return member


def list_members() -> list[Member]:
    """Return all members ordered by ID."""
    return [store.members[k] for k in sorted(store.members.keys())]


def compute_member_workload(member_id: str) -> MemberWorkload:
    """Aggregate open, in-progress, and completed task load for a member."""
    member = get_member(member_id)
    member_tasks = [t for t in store.tasks.values() if t.assignee_id == member_id]
    open_tasks = sum(1 for t in member_tasks if t.status != TaskStatus.DONE)
    in_progress = sum(1 for t in member_tasks if t.status == TaskStatus.IN_PROGRESS)
    completed = sum(1 for t in member_tasks if t.status == TaskStatus.DONE)
    allocated_hours = sum(t.estimate_hours for t in member_tasks if t.status != TaskStatus.DONE)
    utilization = round((allocated_hours / member.weekly_capacity_hours) * 100.0, 2)
    return MemberWorkload(
        member_id=member_id,
        open_tasks=open_tasks,
        in_progress_tasks=in_progress,
        completed_tasks=completed,
        allocated_hours=allocated_hours,
        weekly_capacity_hours=member.weekly_capacity_hours,
        utilization_pct=utilization,
    )
