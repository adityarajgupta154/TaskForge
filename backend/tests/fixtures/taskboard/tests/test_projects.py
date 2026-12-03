"""Tests for project board creation, listing, and archiving."""

from fastapi.testclient import TestClient


def test_create_project_and_duplicate_key_conflict(client: TestClient) -> None:
    resp = client.post(
        "/projects",
        json={
            "id": "proj-mobile",
            "name": "Mobile App",
            "key": "mob",
            "description": "iOS and Android clients",
            "owner_id": "mem-alice",
        },
    )
    assert resp.status_code == 201
    assert resp.json()["key"] == "MOB"

    conflict = client.post(
        "/projects",
        json={"id": "proj-mob2", "name": "Other", "key": "MOB"},
    )
    assert conflict.status_code == 409


def test_archive_project_filters_listing(client: TestClient) -> None:
    upd = client.patch("/projects/proj-web", json={"archived": True, "name": "Web Legacy"})
    assert upd.status_code == 200
    assert upd.json()["archived"] is True

    active = client.get("/projects")
    assert [p["id"] for p in active.json()] == ["proj-core"]

    all_projects = client.get("/projects", params={"include_archived": "true"})
    assert [p["id"] for p in all_projects.json()] == ["proj-core", "proj-web"]


def test_missing_project_returns_404(client: TestClient) -> None:
    resp = client.get("/projects/proj-unknown")
    assert resp.status_code == 404
