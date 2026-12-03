"""Project board routes."""

from fastapi import APIRouter, Query, status

from app.models.project import Project, ProjectCreate, ProjectUpdate
from app.services import project_service

router = APIRouter(prefix="/projects", tags=["projects"])


@router.post("", response_model=Project, status_code=status.HTTP_201_CREATED)
def create_project_endpoint(payload: ProjectCreate) -> Project:
    """Create a project board."""
    return project_service.create_project(payload)


@router.get("", response_model=list[Project])
def list_projects_endpoint(include_archived: bool = Query(default=False)) -> list[Project]:
    """List project boards."""
    return project_service.list_projects(include_archived=include_archived)


@router.get("/{project_id}", response_model=Project)
def get_project_endpoint(project_id: str) -> Project:
    """Fetch project details."""
    return project_service.get_project(project_id)


@router.patch("/{project_id}", response_model=Project)
def update_project_endpoint(project_id: str, payload: ProjectUpdate) -> Project:
    """Update project metadata or archive state."""
    return project_service.update_project(project_id, payload)
