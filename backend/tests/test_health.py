"""Tests for FastAPI /health endpoint."""

from fastapi.testclient import TestClient
from sqlmodel import Session

from app.db import get_session
from app.main import app


def test_health_endpoint_returns_ok(session: Session) -> None:
    """GET /health returns status=ok and database=ok."""

    def _override_session():
        yield session

    app.dependency_overrides[get_session] = _override_session
    try:
        with TestClient(app) as client:
            resp = client.get("/health")
        assert resp.status_code == 200
        body = resp.json()
        assert body["status"] == "ok"
        assert body["database"] == "ok"

        details = client.get("/health/details")
        assert details.status_code == 200
        d_body = details.json()
        assert d_body["status"] in ("ok", "degraded")
        names = {c["name"] for c in d_body["checks"]}
        assert {"Database (SQLite)", "LLM Provider", "Docker Daemon", "Python Sandbox Image", "Node Sandbox Image"} <= names
    finally:
        app.dependency_overrides.clear()
