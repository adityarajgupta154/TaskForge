"""Demo data loader endpoint."""

from fastapi import APIRouter, Depends
from sqlmodel import Session

from app.db import get_session
from app.services.demo_loader import load_demo_data

router = APIRouter(prefix="/demo", tags=["demo"])


@router.post("/load")
def load_demo_endpoint(session: Session = Depends(get_session)) -> dict[str, int]:
    """Load 16 precomputed labeled demo tasks into SQLite and tasks/."""
    return load_demo_data(session)
