"""Deterministic in-memory storage and seed data for Taskboard."""

from datetime import date

from app.models.member import Member
from app.models.project import Project
from app.models.task import TaskItem, TaskPriority, TaskStatus

DEFAULT_REFERENCE_DATE = date(2026, 6, 15)


class TaskboardStore:
    """In-memory data store holding members, projects, and tasks."""

    def __init__(self) -> None:
        self.members: dict[str, Member] = {}
        self.projects: dict[str, Project] = {}
        self.tasks: dict[str, TaskItem] = {}
        self._task_seq: int = 1
        self._comment_seq: int = 1

    def next_task_id(self, project_key: str) -> str:
        """Allocate deterministic sequential task identifier like CORE-1."""
        tid = f"{project_key.upper()}-{self._task_seq}"
        self._task_seq += 1
        return tid

    def next_comment_id(self) -> str:
        """Allocate deterministic sequential comment identifier."""
        cid = f"cmt-{self._comment_seq}"
        self._comment_seq += 1
        return cid

    def reset(self, *, seed: bool = True) -> None:
        """Clear and optionally re-seed deterministic sample records."""
        self.members.clear()
        self.projects.clear()
        self.tasks.clear()
        self._task_seq = 1
        self._comment_seq = 1
        if not seed:
            return

        self.members["mem-alice"] = Member(
            id="mem-alice",
            name="Alice Chen",
            email="alice@taskboard.dev",
            role="lead",
            weekly_capacity_hours=40,
        )
        self.members["mem-bob"] = Member(
            id="mem-bob",
            name="Bob Patel",
            email="bob@taskboard.dev",
            role="engineer",
            weekly_capacity_hours=32,
        )
        self.projects["proj-core"] = Project(
            id="proj-core",
            name="Core Platform",
            key="CORE",
            description="Backend API and worker infrastructure",
            owner_id="mem-alice",
        )
        self.projects["proj-web"] = Project(
            id="proj-web",
            name="Web Dashboard",
            key="WEB",
            description="Customer workspace UI",
            owner_id="mem-bob",
        )
        self.tasks["CORE-1"] = TaskItem(
            id="CORE-1",
            project_id="proj-core",
            title="Implement JWT key rotation",
            description="Support dual-signing keys during rollout window",
            priority=TaskPriority.HIGH,
            status=TaskStatus.IN_PROGRESS,
            assignee_id="mem-alice",
            due_date=date(2026, 6, 10),
            estimate_hours=8,
            labels=["security", "auth"],
        )
        self.tasks["CORE-2"] = TaskItem(
            id="CORE-2",
            project_id="proj-core",
            title="Add SQLite connection pooling metrics",
            description="Expose active connections and wait time",
            priority=TaskPriority.MEDIUM,
            status=TaskStatus.TODO,
            assignee_id="mem-bob",
            due_date=date(2026, 6, 20),
            estimate_hours=6,
            labels=["observability"],
        )
        self.tasks["WEB-3"] = TaskItem(
            id="WEB-3",
            project_id="proj-web",
            title="Fix keyboard navigation in board columns",
            description="Arrow keys move focus cleanly across cards",
            priority=TaskPriority.LOW,
            status=TaskStatus.DONE,
            assignee_id="mem-bob",
            due_date=date(2026, 6, 12),
            estimate_hours=4,
            labels=["a11y"],
        )
        self._task_seq = 4


store = TaskboardStore()
store.reset(seed=True)


def reset_store(*, seed: bool = True) -> None:
    """Reset the global Taskboard store."""
    store.reset(seed=seed)
