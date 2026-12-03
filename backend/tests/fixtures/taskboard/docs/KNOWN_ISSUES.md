# Known Imperfections (Baseline Notes)

1. `task_service.list_overdue_tasks` compares `task.due_date <= reference_date`, treating tasks due exactly on `reference_date` as overdue instead of strictly `<`.
2. `project_service.archive_project` does not transition remaining open tasks to `archived` or prevent new tasks from being added to an archived project.
3. Duplicate assignee emails are normalized cleanly in `create_member`, while empty whitespace-only titles on `TaskUpdate` are not stripped/validated.
