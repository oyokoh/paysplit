"""Wallets, beneficiaries and split rules: CRUD, ownership, validation, gating."""
from tests.helpers import (
    auth_headers,
    create_beneficiary,
    create_rule,
    create_wallet,
    make_verified_user,
    register,
)


def test_wallet_crud_roundtrip(client):
    headers, _ = make_verified_user(client)
    wallet = create_wallet(client, headers, name="Rent Fund",
                           target=2_000_000_00)
    assert wallet["category"] == "Rent Fund" or wallet["name"] == "Rent Fund"
    wid = wallet["id"]

    got = client.get(f"/wallets/{wid}", headers=headers).json()
    assert got["balance_kobo"] == 0 and got["target_amount_kobo"] == 2_000_000_00

    resp = client.patch(f"/wallets/{wid}", headers=headers,
                        json={"name": "Rent", "target_amount_kobo": 3_000_000_00})
    assert resp.status_code == 200 and resp.json()["name"] == "Rent"

    assert client.get("/wallets/", headers=headers).json() != []

    assert client.delete(f"/wallets/{wid}", headers=headers).status_code == 200
    assert client.get(f"/wallets/{wid}", headers=headers).status_code == 404


def test_wallet_validation_rejects_bad_category_and_target(client):
    headers, _ = make_verified_user(client)
    assert client.post("/wallets/", headers=headers,
                       json={"name": "X Fund", "category": "Crypto"}).status_code == 422
    assert client.post("/wallets/", headers=headers,
                       json={"name": "X Fund",
                             "target_amount_kobo": -5}).status_code == 422
    assert client.post("/wallets/", headers=headers,
                       json={"name": "X", "category": "Savings"}).status_code == 422


def test_wallet_ownership_scoped(client):
    headers_a, _ = make_verified_user(client, email="a@example.com")
    make_verified_user(client, email="b@example.com")
    wallet = create_wallet(client, headers_a)
    headers_b = auth_headers(client, email="b@example.com")

    assert client.get(f"/wallets/{wallet['id']}", headers=headers_b).status_code == 404
    assert client.patch(f"/wallets/{wallet['id']}", headers=headers_b,
                        json={"name": "Hijacked"}).status_code == 404
    assert client.delete(f"/wallets/{wallet['id']}",
                         headers=headers_b).status_code == 404


def test_beneficiary_masks_account_number(client):
    headers, _ = make_verified_user(client)
    ben = create_beneficiary(client, headers, account_number="0123456789")
    assert ben["account_number_masked"].startswith("***")
    assert "0123456789" not in str(ben)

    listed = client.get("/beneficiaries/", headers=headers).json()
    assert len(listed) == 1 and listed[0]["account_number_masked"]


def test_beneficiary_crud_and_validation(client):
    headers, _ = make_verified_user(client)
    ben = create_beneficiary(client, headers)

    resp = client.patch(f"/beneficiaries/{ben['id']}", headers=headers,
                        json={"name": "Mum Adaeze", "category": "Family"})
    assert resp.status_code == 200 and resp.json()["name"] == "Mum Adaeze"

    bad = {"name": "Bad", "category": "Family", "bank_name": "Test Bank",
           "bank_code": "011", "account_number": "12AB456789"}
    assert client.post("/beneficiaries/", json=bad, headers=headers).status_code == 422

    assert client.delete(f"/beneficiaries/{ben['id']}", headers=headers).status_code == 200
    assert client.get(f"/beneficiaries/{ben['id']}", headers=headers).status_code == 404


def test_beneficiary_ownership_scoped(client):
    headers_a, _ = make_verified_user(client, email="a@example.com")
    make_verified_user(client, email="b@example.com")
    ben = create_beneficiary(client, headers_a)
    headers_b = auth_headers(client, email="b@example.com")

    assert client.get(f"/beneficiaries/{ben['id']}",
                      headers=headers_b).status_code == 404
    assert client.delete(f"/beneficiaries/{ben['id']}",
                         headers=headers_b).status_code == 404


def test_split_rule_validation(client):
    headers, _ = make_verified_user(client)
    wallet = create_wallet(client, headers)
    ben = create_beneficiary(client, headers)

    # Percentage rule with an amount instead -> 422.
    bad = {"name": "Bad Pct", "rule_type": "percentage", "percentage": 10,
           "amount_kobo": 500, "wallet_id": wallet["id"]}
    assert client.post("/split-rules/", json=bad, headers=headers).status_code == 422

    # Fixed rule without amount -> 422.
    bad = {"name": "Bad Fixed", "rule_type": "fixed", "wallet_id": wallet["id"]}
    assert client.post("/split-rules/", json=bad, headers=headers).status_code == 422

    # Both destination and neither -> 422.
    bad = {"name": "Both", "rule_type": "fixed", "amount_kobo": 100,
           "wallet_id": wallet["id"], "beneficiary_id": ben["id"]}
    assert client.post("/split-rules/", json=bad, headers=headers).status_code == 422
    bad = {"name": "Neither", "rule_type": "fixed", "amount_kobo": 100}
    assert client.post("/split-rules/", json=bad, headers=headers).status_code == 422

    # Priority outside 1..10 -> 422.
    bad = {"name": "Prio", "rule_type": "fixed", "amount_kobo": 100,
           "wallet_id": wallet["id"], "priority": 11}
    assert client.post("/split-rules/", json=bad, headers=headers).status_code == 422


def test_one_rule_per_destination(client):
    headers, _ = make_verified_user(client)
    wallet = create_wallet(client, headers)
    first = create_rule(client, headers, wallet_id=wallet["id"],
                        rule_type="fixed", amount_kobo=100_000, name="First")
    assert first["status"] == "active"

    resp = client.post("/split-rules/", headers=headers, json={
        "name": "Second", "rule_type": "percentage", "percentage": 5,
        "wallet_id": wallet["id"],
    })
    assert resp.status_code in (400, 409)


def test_rule_lifecycle_draft_activate_pause_delete(client):
    headers, _ = make_verified_user(client)
    wallet = create_wallet(client, headers)

    # Draft by default.
    resp = client.post("/split-rules/", headers=headers, json={
        "name": "Draft rule", "rule_type": "fixed", "amount_kobo": 100_000,
        "wallet_id": wallet["id"],
    })
    assert resp.status_code == 201 and resp.json()["status"] == "draft"

    rid = resp.json()["id"]
    resp = client.patch(f"/split-rules/{rid}", headers=headers,
                        json={"status": "active"})
    assert resp.status_code == 200 and resp.json()["status"] == "active"

    resp = client.patch(f"/split-rules/{rid}", headers=headers,
                        json={"status": "paused"})
    assert resp.status_code == 200 and resp.json()["status"] == "paused"
    assert resp.json()["is_active"] is False

    assert client.delete(f"/split-rules/{rid}", headers=headers).status_code == 200


def test_rule_ownership_scoped(client):
    headers_a, _ = make_verified_user(client, email="a@example.com")
    make_verified_user(client, email="b@example.com")
    wallet = create_wallet(client, headers_a)
    rule = create_rule(client, headers_a, wallet_id=wallet["id"],
                       rule_type="fixed", amount_kobo=100_000)
    headers_b = auth_headers(client, email="b@example.com")

    assert client.get(f"/split-rules/{rule['id']}", headers=headers_b).status_code == 404
    assert client.patch(f"/split-rules/{rule['id']}", headers=headers_b,
                        json={"status": "paused"}).status_code == 404
    assert client.delete(f"/split-rules/{rule['id']}",
                         headers=headers_b).status_code == 404


def test_email_unverified_user_cannot_create_wallet(client):
    register(client)
    resp = client.post("/auth/login", json={"email": "ada@example.com",
                                            "password": "Passw0rd1"})
    headers = {"Authorization": f"Bearer {resp.json()['access_token']}"}
    assert client.post("/wallets/", headers=headers,
                       json={"name": "Savings"}).status_code == 403


def test_unverified_user_cannot_execute_or_simulate_payin(client):
    """KYC gating: disbursement actions blocked until verified (FR-06)."""
    reg = register(client)
    client.post("/auth/verify-email", json={"token": reg["dev_verification_token"]})
    headers = auth_headers(client)
    client.patch("/auth/me", headers=headers,
                 json={"country_code": "NG", "phone_number": "+2348012345678"})

    assert client.post("/splits/simulate-payin", headers=headers,
                       json={"salary_kobo": 600_000_00}).status_code == 403
    assert client.post("/splits/execute", headers=headers, json={}).status_code == 403

    resp = client.post("/kyc/verify", headers=headers,
                       json={"identifier_type": "nin", "identifier": "12345678901"})
    assert resp.status_code == 200 and resp.json()["kyc_status"] == "approved"

    # KYC approved -> salary account provisioned -> pay-in now allowed.
    assert client.post("/splits/simulate-payin", headers=headers,
                       json={"salary_kobo": 600_000_00}).status_code == 200
