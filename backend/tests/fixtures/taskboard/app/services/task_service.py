"""Task CRUD, workflow transitions, assignment, comments, and overdue queries."""

from datetime import date
from typing import Optional
from fastapi import HTTPException, status

from app.models.task import (
    Comment,
    CommentCreate,
    TaskCreate,
    TaskItem,
    TaskPriority,
    TaskStatus,
    TaskUpdate,
)
from app.services.member_service import get_member
from app.services.project_service import get_project
from app.storage import DEFAULT_REFERENCE_DATE, store


def create_task(payload: TaskCreate) -> TaskItem:
    """Create a task under an existing project and optional assignee."""
    project = get_project(payload.project_id)
    if payload.assignee_id is not None:
        get_member(payload.assignee_id)
    clean_title = payload.title.strip()
    if not clean_title:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Task title must not be blank.",
        )
    task_id = store.next_task_id(project.key)
    item = TaskItem(
        id=task_id,
        project_id=project.id,
        title=clean_title,
        description=payload.description.strip(),
        priority=payload.priority,
        status=payload.status,
        assignee_id=payload.assignee_id,
        due_date=payload.due_date,
        estimate_hours=payload.estimate_hours,
        labels=sorted({lbl.strip().lower() for lbl in payload.labels if lbl.strip()}),
    )
    store.tasks[item.id] = item
    return item


def get_task(task_id: str) -> TaskItem:
    """Fetch task by ID or raise 404."""
    task = store.tasks.get(task_id)
    if task is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Task '{task_id}' not found.",
        )
    return task


def list_tasks(
    *,
    project_id: Optional[str] = None,
    assignee_id: Optional[str] = None,
    task_status: Optional[TaskStatus] = None,
    priority: Optional[TaskPriority] = None,
) -> list[TaskItem]:
    """Filter and return tasks sorted by identifier."""
    results: list[TaskItem] = []
    for item in store.tasks.values():
        if project_id and item.project_id != project_id:
            continue
        if assignee_id and item.assignee_id != assignee_id:
            continue
        if task_status and item.status != task_status:
            continue
        if priority and item.priority != priority:
            continue
        results.append(item)
    return sorted(results, key=lambda t: t.id)


def update_task(task_id: str, payload: TaskUpdate) -> TaskItem:
    """Update editable task fields."""
    item = get_task(task_id)
    if payload.title is not None:
        item.title = payload.title
    if payload.description is not None:
        item.description = payload.description.strip()
    if payload.priority is not None:
        item.priority = payload.priority
    if payload.status is not None:
        item.status = payload.status
    if payload.due_date is not None:
        item.due_date = payload.due_date
    if payload.estimate_hours is not None:
        item.estimate_hours = payload.estimate_hours
    if payload.labels is not None:
        item.labels = sorted({lbl.strip().lower() for lbl in payload.labels if lbl.strip()})
    return item


def assign_task(task_id: str, assignee_id: Optional[str]) -> TaskItem:
    """Assign a task to an active member or clear assignment."""
    item = get_task(task_id)
    if assignee_id is not None:
        get_member(assignee_id)
    item.assignee_id = assignee_id
    return item


def add_comment(task_id: str, payload: CommentCreate, *, as_of: Optional[date] = None) -> Comment:
    """Append a comment from an existing member to a task."""
    item = get_task(task_id)
    get_member(payload.author_id)
    comment = Comment(
        id=store.next_comment_id(),
        task_id=item.id,
        author_id=payload.author_id,
        body=payload.body.strip(),
        created_date=as_of or DEFAULT_REFERENCE_DATE,
    )
    item.comments.append(comment)
    return comment


def delete_task(task_id: str) -> None:
    """Delete a task permanently or raise 404."""
    get_task(task_id)
    del store.tasks[task_id]


def list_overdue_tasks(reference_date: Optional[date] = None) -> list[TaskItem]:
    """Return unfinished tasks whose due_date has passed relative to reference_date."""
    cutoff = reference_date or DEFAULT_REFERENCE_DATE
    overdue = [
        item
        for item in store.tasks.values()
        if item.status != TaskStatus.DONE and item.due_date is not None and item.due_date <= cutoff
    ]
    return sorted(overdue, key=lambda t: (t.due_date or cutoff, t.id))
