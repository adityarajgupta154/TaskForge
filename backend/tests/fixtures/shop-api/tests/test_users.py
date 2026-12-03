"""Tests for user registration and profile management."""

from fastapi.testclient import TestClient


def test_create_and_fetch_user(client: TestClient) -> None:
    """Registering a user normalizes email and returns created profile."""
    resp = client.post(
        "/users",
        json={
            "email": "Bob.Smith@Example.com",
            "full_name": "Bob Smith",
            "tier": "plus",
            "shipping_address": "500 Pine St, Seattle, WA 98101",
        },
    )
    assert resp.status_code == 201
    user = resp.json()
    assert user["email"] == "bob.smith@example.com"
    assert user["tier"] == "plus"

    fetch = client.get(f"/users/{user['id']}")
    assert fetch.status_code == 200
    assert fetch.json()["full_name"] == "Bob Smith"


def test_duplicate_email_and_invalid_email_rejected(client: TestClient) -> None:
    """Duplicate emails return 409 and malformed emails return 422."""
    dup = client.post(
        "/users",
        json={"email": "ALICE@example.com", "full_name": "Alice Two"},
    )
    assert dup.status_code == 409

    bad = client.post(
        "/users",
        json={"email": "not-an-email", "full_name": "Invalid"},
    )
    assert bad.status_code == 422


def test_update_user_profile(client: TestClient) -> None:
    """PATCH updates tier and shipping address without altering email."""
    resp = client.patch(
        "/users/user-0001",
        json={"tier": "vip", "shipping_address": "742 Evergreen Terrace"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["tier"] == "vip"
    assert body["shipping_address"] == "742 Evergreen Terrace"
    assert body["email"] == "alice@example.com"
