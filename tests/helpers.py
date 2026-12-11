"""Shared API helpers for the test suite (plain functions, imported by tests)."""
import pytest

from fastapi.testclient import TestClient


def register(client, email="ada@example.com", password="Passw0rd1"):
    resp = client.post(
        "/auth/register",
        json={
            "first_name": "Ada",
            "last_name": "Lovelace",
            "email": email,
            "password": password,
            "confirm_password": password,
        },
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def login(client, email="ada@example.com", password="Passw0rd1"):
    resp = client.post("/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200, resp.text
    return resp.json()


def auth_headers(client, email="ada@example.com", password="Passw0rd1"):
    tokens = login(client, email, password)
    return {"Authorization": f"Bearer {tokens['access_token']}"}


def make_verified_user(client, email="ada@example.com", password="Passw0rd1"):
    """Full onboarding: register -> verify email -> profile -> KYC.
    Returns (headers, user_id)."""
    reg = register(client, email, password)
    token = reg.get("dev_verification_token")
    assert token, "dev verification token missing in test env"
    resp = client.post("/auth/verify-email", json={"token": token})
    assert resp.status_code == 200, resp.text

    headers = auth_headers(client, email, password)
    resp = client.patch(
        "/auth/me",
        json={"country_code": "NG", "phone_number": "+2348012345678",
              "expected_salary_day": 28},
        headers=headers,
    )
    assert resp.status_code == 200, resp.text

    resp = client.post(
        "/kyc/verify",
        json={"identifier_type": "nin", "identifier": "12345678901"},
        headers=headers,
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["kyc_status"] == "approved"
    return headers, reg["user_id"]


def create_wallet(client, headers, name="Savings", target=None):
    payload = {"name": name, "category": "Savings"}
    if target:
        payload["target_amount_kobo"] = target
    resp = client.post("/wallets/", json=payload, headers=headers)
    assert resp.status_code == 201, resp.text
    return resp.json()


def create_beneficiary(client, headers, account_number="0123456789", name="Mum"):
    resp = client.post(
        "/beneficiaries/",
        json={
            "name": name,
            "category": "Family",
            "bank_name": "Test Bank",
            "bank_code": "011",
            "account_number": account_number,
        },
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def create_rule(client, headers, wallet_id=None, beneficiary_id=None,
                rule_type="fixed", amount_kobo=None, percentage=None,
                priority=1, status="active", name="Rule"):
    payload = {
        "name": name,
        "rule_type": rule_type,
        "priority": priority,
        "status": status,
    }
    if wallet_id is not None:
        payload["wallet_id"] = wallet_id
    if beneficiary_id is not None:
        payload["beneficiary_id"] = beneficiary_id
    if amount_kobo is not None:
        payload["amount_kobo"] = amount_kobo
    if percentage is not None:
        payload["percentage"] = percentage
    resp = client.post("/split-rules/", json=payload, headers=headers)
    assert resp.status_code == 201, resp.text
    return resp.json()
