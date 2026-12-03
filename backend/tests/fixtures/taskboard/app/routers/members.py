"""Member / assignee routes."""

from fastapi import APIRouter, status

from app.models.member import Member, MemberCreate, MemberWorkload
from app.services import member_service

router = APIRouter(prefix="/members", tags=["members"])


@router.post("", response_model=Member, status_code=status.HTTP_201_CREATED)
def create_member_endpoint(payload: MemberCreate) -> Member:
    """Register a team member."""
    return member_service.create_member(payload)


@router.get("", response_model=list[Member])
def list_members_endpoint() -> list[Member]:
    """List all registered members."""
    return member_service.list_members()


@router.get("/{member_id}", response_model=Member)
def get_member_endpoint(member_id: str) -> Member:
    """Get a single member profile."""
    return member_service.get_member(member_id)


@router.get("/{member_id}/workload", response_model=MemberWorkload)
def get_member_workload_endpoint(member_id: str) -> MemberWorkload:
    """Return task allocation and capacity utilization for a member."""
    return member_service.compute_member_workload(member_id)
