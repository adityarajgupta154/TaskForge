"""Shared pytest fixtures resetting Taskboard store deterministically."""

from collections.abc import Generator
import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.storage import reset_store


@pytest.fixture(autouse=True)
def clean_store() -> Generator[None, None, None]:
    """Reset the in-memory store before each test."""
    reset_store(seed=True)
    yield


@pytest.fixture
def client() -> Generator[TestClient, None, None]:
    """Provide a FastAPI TestClient against the Taskboard app."""
    with TestClient(app) as test_client:
        yield test_client
