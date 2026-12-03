"""Project creation, listing, and update services."""

from fastapi import HTTPException, status

from app.models.project import Project, ProjectCreate, ProjectUpdate
from app.services.member_service import get_member
from app.storage import store


def create_project(payload: ProjectCreate) -> Project:
    """Create a project board with unique ID and project key."""
    if payload.id in store.projects:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Project '{payload.id}' already exists.",
        )
    norm_key = payload.key.strip().upper()
    if any(p.key == norm_key for p in store.projects.values()):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Project key '{norm_key}' is already in use.",
        )
    if payload.owner_id is not None:
        get_member(payload.owner_id)
    project = Project(
        id=payload.id.strip(),
        name=payload.name.strip(),
        key=norm_key,
        description=payload.description.strip(),
        owner_id=payload.owner_id,
    )
    store.projects[project.id] = project
    return project


def get_project(project_id: str) -> Project:
    """Fetch a project board by ID or raise 404."""
    project = store.projects.get(project_id)
    if project is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Project '{project_id}' not found.",
        )
    return project


def list_projects(*, include_archived: bool = False) -> list[Project]:
    """List project boards optionally filtered by archive flag."""
    projects = [
        p for p in store.projects.values() if include_archived or not p.archived
    ]
    return sorted(projects, key=lambda p: p.id)


def update_project(project_id: str, payload: ProjectUpdate) -> Project:
    """Update project name, description, or archive flag."""
    project = get_project(project_id)
    if payload.name is not None:
        project.name = payload.name.strip()
    if payload.description is not None:
        project.description = payload.description.strip()
    if payload.archived is not None:
        project.archived = payload.archived
    return project
