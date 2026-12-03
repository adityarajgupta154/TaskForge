"""Tests for task lifecycle, assignment, comments, and overdue filters."""

from fastapi.testclient import TestClient


def test_health_endpoint(client: TestClient) -> None:
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok", "service": "taskboard"}


def test_create_and_filter_tasks(client: TestClient) -> None:
    created = client.post(
        "/tasks",
        json={
            "project_id": "proj-core",
            "title": "Add OpenAPI rate-limit headers",
            "priority": "high",
            "assignee_id": "mem-alice",
            "due_date": "2026-06-18",
            "estimate_hours": 5,
            "labels": ["API", "RateLimit", "api"],
        },
    )
    assert created.status_code == 201
    body = created.json()
    assert body["id"] == "CORE-4"
    assert body["labels"] == ["api", "ratelimit"]

    filtered = client.get("/tasks", params={"project_id": "proj-core", "priority": "high"})
    assert [t["id"] for t in filtered.json()] == ["CORE-1", "CORE-4"]


def test_update_and_reassign_task(client: TestClient) -> None:
    patched = client.patch(
        "/tasks/CORE-2",
        json={"status": "in_progress", "estimate_hours": 10},
    )
    assert patched.status_code == 200
    assert patched.json()["status"] == "in_progress"
    assert patched.json()["estimate_hours"] == 10

    assigned = client.post("/tasks/CORE-2/assign", json={"assignee_id": "mem-alice"})
    assert assigned.status_code == 200
    assert assigned.json()["assignee_id"] == "mem-alice"

    bad_assign = client.post("/tasks/CORE-2/assign", json={"assignee_id": "mem-ghost"})
    assert bad_assign.status_code == 404


def test_add_comment_and_delete_task(client: TestClient) -> None:
    cmt = client.post(
        "/tasks/CORE-1/comments",
        json={"author_id": "mem-bob", "body": "Verified dual-key rotation locally."},
    )
    assert cmt.status_code == 201
    assert cmt.json()["id"] == "cmt-1"
    assert cmt.json()["created_date"] == "2026-06-15"

    task = client.get("/tasks/CORE-1")
    assert len(task.json()["comments"]) == 1

    deleted = client.delete("/tasks/CORE-1")
    assert deleted.status_code == 204
    assert client.get("/tasks/CORE-1").status_code == 404


def test_overdue_tasks_query(client: TestClient) -> None:
    resp = client.get("/tasks/overdue", params={"as_of": "2026-06-15"})
    assert resp.status_code == 200
    # WEB-3 is done so excluded; CORE-1 due 2026-06-10 is overdue
    assert [t["id"] for t in resp.json()] == ["CORE-1"]
