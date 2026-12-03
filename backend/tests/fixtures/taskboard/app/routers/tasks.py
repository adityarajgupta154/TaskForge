"""Task, assignment, comment, and overdue routes."""

from datetime import date
from typing import Optional
from fastapi import APIRouter, Query, Response, status

from app.models.task import (
    Comment,
    CommentCreate,
    TaskAssignRequest,
    TaskCreate,
    TaskItem,
    TaskPriority,
    TaskStatus,
    TaskUpdate,
)
from app.services import task_service

router = APIRouter(prefix="/tasks", tags=["tasks"])


@router.post("", response_model=TaskItem, status_code=status.HTTP_201_CREATED)
def create_task_endpoint(payload: TaskCreate) -> TaskItem:
    """Create a task on a project board."""
    return task_service.create_task(payload)


@router.get("/overdue", response_model=list[TaskItem])
def list_overdue_endpoint(as_of: Optional[date] = Query(default=None)) -> list[TaskItem]:
    """List overdue unfinished tasks relative to reference date."""
    return task_service.list_overdue_tasks(reference_date=as_of)


@router.get("", response_model=list[TaskItem])
def list_tasks_endpoint(
    project_id: Optional[str] = Query(default=None),
    assignee_id: Optional[str] = Query(default=None),
    task_status: Optional[TaskStatus] = Query(default=None, alias="status"),
    priority: Optional[TaskPriority] = Query(default=None),
) -> list[TaskItem]:
    """List tasks matching optional filters."""
    return task_service.list_tasks(
        project_id=project_id,
        assignee_id=assignee_id,
        task_status=task_status,
        priority=priority,
    )


@router.get("/{task_id}", response_model=TaskItem)
def get_task_endpoint(task_id: str) -> TaskItem:
    """Get a single task by ID."""
    return task_service.get_task(task_id)


@router.patch("/{task_id}", response_model=TaskItem)
def update_task_endpoint(task_id: str, payload: TaskUpdate) -> TaskItem:
    """Partially update a task."""
    return task_service.update_task(task_id, payload)


@router.post("/{task_id}/assign", response_model=TaskItem)
def assign_task_endpoint(task_id: str, payload: TaskAssignRequest) -> TaskItem:
    """Assign or unassign a task."""
    return task_service.assign_task(task_id, payload.assignee_id)


@router.post("/{task_id}/comments", response_model=Comment, status_code=status.HTTP_201_CREATED)
def add_comment_endpoint(task_id: str, payload: CommentCreate) -> Comment:
    """Add a comment to a task."""
    return task_service.add_comment(task_id, payload)


@router.delete("/{task_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_task_endpoint(task_id: str) -> Response:
    """Delete a task."""
    task_service.delete_task(task_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
