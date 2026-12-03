"""Tests for member registration and workload endpoints."""

from fastapi.testclient import TestClient


def test_list_and_get_member(client: TestClient) -> None:
    resp = client.get("/members")
    assert resp.status_code == 200
    ids = [m["id"] for m in resp.json()]
    assert ids == ["mem-alice", "mem-bob"]

    single = client.get("/members/mem-alice")
    assert single.status_code == 200
    assert single.json()["role"] == "lead"


def test_create_member_rejects_duplicate_email(client: TestClient) -> None:
    created = client.post(
        "/members",
        json={
            "id": "mem-carol",
            "name": "Carol Singh",
            "email": "carol@taskboard.dev",
            "weekly_capacity_hours": 40,
        },
    )
    assert created.status_code == 201
    assert created.json()["email"] == "carol@taskboard.dev"

    dup = client.post(
        "/members",
        json={
            "id": "mem-carol-2",
            "name": "Carol Clone",
            "email": "CAROL@taskboard.dev",
        },
    )
    assert dup.status_code == 409


def test_member_workload_summary(client: TestClient) -> None:
    resp = client.get("/members/mem-bob/workload")
    assert resp.status_code == 200
    data = resp.json()
    assert data["open_tasks"] == 1
    assert data["completed_tasks"] == 1
    assert data["allocated_hours"] == 6
    assert data["utilization_pct"] == 18.75
