"""Task, comment, and status transition schemas."""

from datetime import date
from enum import Enum
from typing import Optional
from pydantic import BaseModel, Field


class TaskStatus(str, Enum):
    """Supported workflow columns on a project board."""

    TODO = "todo"
    IN_PROGRESS = "in_progress"
    IN_REVIEW = "in_review"
    DONE = "done"


class TaskPriority(str, Enum):
    """Task urgency levels."""

    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    URGENT = "urgent"


class TaskCreate(BaseModel):
    """Payload to create a task under a project."""

    project_id: str
    title: str = Field(min_length=1, max_length=200)
    description: str = ""
    priority: TaskPriority = TaskPriority.MEDIUM
    status: TaskStatus = TaskStatus.TODO
    assignee_id: Optional[str] = None
    due_date: Optional[date] = None
    estimate_hours: int = Field(default=4, ge=1, le=200)
    labels: list[str] = Field(default_factory=list)


class TaskUpdate(BaseModel):
    """Partial update payload for an existing task."""

    title: Optional[str] = None
    description: Optional[str] = None
    priority: Optional[TaskPriority] = None
    status: Optional[TaskStatus] = None
    due_date: Optional[date] = None
    estimate_hours: Optional[int] = Field(default=None, ge=1, le=200)
    labels: Optional[list[str]] = None


class TaskAssignRequest(BaseModel):
    """Payload to assign or unassign a task."""

    assignee_id: Optional[str] = None


class CommentCreate(BaseModel):
    """Payload to attach a comment to a task."""

    author_id: str
    body: str = Field(min_length=1, max_length=2000)


class Comment(BaseModel):
    """Stored task comment."""

    id: str
    task_id: str
    author_id: str
    body: str
    created_date: date


class TaskItem(BaseModel):
    """Stored project task record."""

    id: str
    project_id: str
    title: str
    description: str = ""
    priority: TaskPriority = TaskPriority.MEDIUM
    status: TaskStatus = TaskStatus.TODO
    assignee_id: Optional[str] = None
    due_date: Optional[date] = None
    estimate_hours: int = 4
    labels: list[str] = Field(default_factory=list)
    comments: list[Comment] = Field(default_factory=list)
