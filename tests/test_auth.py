"""Authentication, sessions, email verification and password flows."""
import re

from app.routes.auth import MAX_FAILED_LOGINS
from tests.helpers import auth_headers, login, register


def test_register_success_and_duplicate_rejected(client):
    body = register(client)
    assert body["email"] == "ada@example.com"
    assert "dev_verification_token" in body  # sandbox convenience only

    resp = client.post(
        "/auth/register",
        json={
            "first_name": "Ada", "last_name": "Again",
            "email": "ada@example.com", "password": "Passw0rd1",
            "confirm_password": "Passw0rd1",
        },
    )
    assert resp.status_code == 409


def test_register_weak_password_and_mismatch_rejected(client):
    weak = {"first_name": "A", "last_name": "B", "email": "w@example.com",
            "password": "password", "confirm_password": "password"}
    assert client.post("/auth/register", json=weak).status_code == 422

    mismatch = {"first_name": "A", "last_name": "B", "email": "w@example.com",
                "password": "Passw0rd1", "confirm_password": "Passw0rd2"}
    assert client.post("/auth/register", json=mismatch).status_code == 422

    bad_email = {"first_name": "A", "last_name": "B", "email": "not-an-email",
                 "password": "Passw0rd1", "confirm_password": "Passw0rd1"}
    assert client.post("/auth/register", json=bad_email).status_code == 422


def test_login_and_bad_credentials(client):
    register(client)
    tokens = login(client)
    assert tokens["access_token"] and tokens["refresh_token"]

    resp = client.post("/auth/login", json={"email": "ada@example.com",
                                            "password": "WrongPass1"})
    assert resp.status_code == 401

    resp = client.post("/auth/login", json={"email": "ghost@example.com",
                                            "password": "Whatever1"})
    assert resp.status_code == 401  # same response for unknown user


def test_account_lockout_after_repeated_failures(client):
    register(client)
    for _ in range(MAX_FAILED_LOGINS):
        resp = client.post("/auth/login", json={"email": "ada@example.com",
                                                "password": "WrongPass1"})
        assert resp.status_code == 401
    resp = client.post("/auth/login", json={"email": "ada@example.com",
                                            "password": "Passw0rd1"})
    assert resp.status_code == 429  # locked even with correct password


def test_verify_email_then_me(client):
    reg = register(client)
    resp = client.post("/auth/verify-email", json={"token": reg["dev_verification_token"]})
    assert resp.status_code == 200

    headers = auth_headers(client)
    me = client.get("/auth/me", headers=headers).json()
    assert me["email_verified"] is True
    assert me["kyc_status"] == "not_started"
    assert me["salary_balance_kobo"] == 0


def test_verify_email_rejects_bad_token(client):
    resp = client.post("/auth/verify-email", json={"token": "x" * 40})
    assert resp.status_code == 400


def test_refresh_rotation_and_reuse_detection(client):
    register(client)
    tokens = login(client)

    resp = client.post("/auth/refresh", json={"refresh_token": tokens["refresh_token"]})
    assert resp.status_code == 200
    new_tokens = resp.json()

    # The old refresh token was rotated: reusing it must fail.
    resp = client.post("/auth/refresh", json={"refresh_token": tokens["refresh_token"]})
    assert resp.status_code == 401

    resp = client.get("/auth/me",
                      headers={"Authorization": f"Bearer {new_tokens['access_token']}"})
    assert resp.status_code == 200


def test_logout_revokes_session(client):
    register(client)
    tokens = login(client)
    headers = {"Authorization": f"Bearer {tokens['access_token']}"}

    assert client.post("/auth/logout",
                       json={"refresh_token": tokens["refresh_token"]},
                       headers=headers).status_code == 200
    resp = client.post("/auth/refresh", json={"refresh_token": tokens["refresh_token"]})
    assert resp.status_code == 401


def test_protected_endpoint_requires_token(client):
    assert client.get("/auth/me").status_code == 401
    assert client.get("/auth/me",
                      headers={"Authorization": "Bearer garbage"}).status_code == 401


def test_password_reset_flow_revokes_sessions(client):
    reg = register(client)
    old_tokens = login(client)

    resp = client.post("/auth/forgot-password", json={"email": "ada@example.com"})
    assert resp.status_code == 200
    # Generic response: unknown emails look identical.
    assert client.post("/auth/forgot-password",
                       json={"email": "ghost@example.com"}).status_code == 200

    # Sandbox convenience: the reset token lands in the in-app notification.
    resp = client.post(
        "/auth/login", json={"email": "ada@example.com", "password": "Passw0rd1"}
    )
    headers = {"Authorization": f"Bearer {resp.json()['access_token']}"}
    notifs = client.get("/notifications/", headers=headers).json()
    body = next(n["body"] for n in notifs if n["type"] == "password_reset")
    token = re.search(r"token \(valid 1 hour\): (\S+)", body).group(1).rstrip(".")

    resp = client.post("/auth/reset-password", json={
        "token": token, "new_password": "NewPassw0rd9",
        "confirm_password": "NewPassw0rd9",
    })
    assert resp.status_code == 200

    # Old session was revoked on reset.
    assert client.get("/auth/me", headers=headers).status_code == 401
    assert client.post("/auth/login", json={"email": "ada@example.com",
                                            "password": "Passw0rd1"}).status_code == 401
    assert client.post("/auth/login", json={"email": "ada@example.com",
                                            "password": "NewPassw0rd9"}).status_code == 200

    # Reset tokens are single-use.
    resp = client.post("/auth/reset-password", json={
        "token": token, "new_password": "ThirdPass0rd", "confirm_password": "ThirdPass0rd",
    })
    assert resp.status_code == 400


def test_change_password(client):
    register(client)
    headers = auth_headers(client)
    resp = client.post("/auth/change-password", headers=headers, json={
        "current_password": "Passw0rd1", "new_password": "NewPassw0rd9",
        "confirm_password": "NewPassw0rd9",
    })
    assert resp.status_code == 200
    assert client.post("/auth/login", json={"email": "ada@example.com",
                                            "password": "Passw0rd1"}).status_code == 401
    assert client.post("/auth/login", json={"email": "ada@example.com",
                                            "password": "NewPassw0rd9"}).status_code == 200


def test_profile_update_and_validation(client):
    reg = register(client)
    client.post("/auth/verify-email", json={"token": reg["dev_verification_token"]})
    headers = auth_headers(client)
    resp = client.patch("/auth/me", headers=headers,
                        json={"country_code": "NG", "phone_number": "+2348012345678",
                              "expected_salary_day": 28})
    assert resp.status_code == 200
    me = resp.json()
    assert me["country_code"] == "NG" and me["expected_salary_day"] == 28

    # Salary day 0 and 32 are invalid.
    assert client.patch("/auth/me", headers=headers,
                        json={"expected_salary_day": 0}).status_code == 422
    assert client.patch("/auth/me", headers=headers,
                        json={"expected_salary_day": 32}).status_code == 422
