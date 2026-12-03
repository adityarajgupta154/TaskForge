# Taskboard API

A deterministic project and sprint-board REST API built with Python 3.11 and FastAPI.
Manages projects, team assignees, tasks with workflow statuses and due dates, comments, and workload summaries.

## Quickstart

```bash
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8002
```

## Endpoints

- `GET /health` — Service health check
- `POST /members`, `GET /members`, `GET /members/{member_id}`, `GET /members/{member_id}/workload`
- `POST /projects`, `GET /projects`, `GET /projects/{project_id}`, `PATCH /projects/{project_id}`
- `POST /tasks`, `GET /tasks`, `GET /tasks/{task_id}`, `PATCH /tasks/{task_id}`, `DELETE /tasks/{task_id}`
- `POST /tasks/{task_id}/assign`, `POST /tasks/{task_id}/comments`, `GET /tasks/overdue`

## Running Tests

```bash
pytest -v
```
