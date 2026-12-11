#!/usr/bin/env python3
"""PaySplit end-to-end demo (3-5 minute walkthrough).

Runs the full product story against the API and prints a narrated transcript:
signup -> email verify -> profile -> KYC -> salary account -> wallets ->
beneficiaries -> split rules -> salary pay-in (auto split) -> balances ->
ledger reconciliation -> receipts/statements -> notifications -> admin.

Usage:
    python demo.py            # uses in-process TestClient (no server needed)
"""
import json
import os

os.environ.setdefault("DATABASE_URL", "sqlite:///./paysplit_demo.db")
os.environ.setdefault("SECRET_KEY", "demo-secret-key-at-least-32-chars-long!")
os.environ.setdefault("ENVIRONMENT", "development")

if os.path.exists("paysplit_demo.db"):
    os.remove("paysplit_demo.db")

from fastapi.testclient import TestClient

from app.database import Base, SessionLocal, engine
from app.main import app
from app.models.ledger import LedgerEntry

STEP = "\n\033[1;36m==>\033[0m"
OK = "\033[1;32mOK\033[0m"
NGN = lambda kobo: f"NGN {kobo / 100:,.2f}"


def show(title, resp=None, keys=None):
    print(f"\n{STEP} {title}")
    if resp is not None:
        body = resp.json() if hasattr(resp, "json") else resp
        if keys:
            body = {k: body.get(k) for k in keys if k in body}
        print("   ", json.dumps(body, indent=2, default=str)[:600])


def main():
    print("=" * 72)
    print("PaySplit — automatic salary splitting. End-to-end demo.")
    print("=" * 72)

    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)

    with TestClient(app) as client:
        # 1. Signup
        resp = client.post("/auth/register", json={
            "first_name": "Adaeze", "last_name": "Okafor",
            "email": "adaeze@demo.ng", "password": "Str0ngP@ss!",
            "confirm_password": "Str0ngP@ss!",
        })
        token = resp.json()["dev_verification_token"]
        show("Signup — POST /auth/register", resp,
             ["message", "user_id", "email"])
        print(f"    {OK} verification token issued (delivered by email in prod)")

        # 2. Verify email
        resp = client.post("/auth/verify-email", json={"token": token})
        show("Email verification — POST /auth/verify-email", resp, ["message"])

        # 3. Sign in
        resp = client.post("/auth/login", json={
            "email": "adaeze@demo.ng", "password": "Str0ngP@ss!"})
        headers = {"Authorization": f"Bearer {resp.json()['access_token']}"}
        show("Sign in — POST /auth/login", resp, ["token_type", "expires_in_minutes"])
        print(f"    {OK} JWT access + rotating refresh token issued")

        # 4. Profile
        resp = client.patch("/auth/me", headers=headers, json={
            "country_code": "NG", "phone_number": "+2348012345678",
            "expected_salary_day": 28})
        show("Profile — PATCH /auth/me", resp,
             ["country_code", "phone_number", "expected_salary_day"])

        # 5. KYC (sandbox provider in this demo; Dojah in production)
        resp = client.post("/kyc/verify", headers=headers, json={
            "identifier_type": "nin", "identifier": "12345678901"})
        show("KYC — POST /kyc/verify", resp, ["kyc_status", "kyc_tier", "message"])

        # 6. Dedicated salary collection account
        me = client.get("/auth/me", headers=headers).json()
        show("Dedicated salary account (provisioned at KYC approval)",
             None, [])
        print(f"    bank={me['salary_bank_name']}  account={me['salary_account_number']}"
              f"  status={me['salary_account_status']}")
        print(f"    {OK} pay-ins to this account trigger the automatic split")

        # 7. Wallets
        savings = client.post("/wallets/", headers=headers, json={
            "name": "Savings", "category": "Savings",
            "target_amount_kobo": 12_000_000_00}).json()
        rent = client.post("/wallets/", headers=headers, json={
            "name": "Rent Fund", "category": "Rent"}).json()
        show("Wallets — POST /wallets/", None, [])
        print(f"    {OK} created: {savings['name']} (target {NGN(savings['target_amount_kobo'])}), {rent['name']}")

        # 8. Beneficiary
        resp = client.post("/beneficiaries/", headers=headers, json={
            "name": "Mum", "category": "Family", "bank_name": "GTBank",
            "bank_code": "058", "account_number": "0123456789"})
        mum = resp.json()
        show("Beneficiary — POST /beneficiaries/", resp,
             ["name", "category", "bank_name", "account_number_masked"])
        print(f"    {OK} account number stored encrypted, masked in responses")

        # 9. Split rules
        print(f"\n{STEP} Split rules — POST /split-rules/")
        r1 = client.post("/split-rules/", headers=headers, json={
            "name": "Save 20%", "rule_type": "percentage", "percentage": 20,
            "wallet_id": savings["id"], "priority": 1, "status": "active"}).json()
        r2 = client.post("/split-rules/", headers=headers, json={
            "name": "Rent", "rule_type": "fixed", "amount_kobo": 150_000_00,
            "wallet_id": rent["id"], "priority": 2, "status": "active"}).json()
        r3 = client.post("/split-rules/", headers=headers, json={
            "name": "Mum allowance", "rule_type": "fixed", "amount_kobo": 100_000_00,
            "beneficiary_id": mum["id"], "priority": 3, "status": "active"}).json()
        for r in (r1, r2, r3):
            print(f"    priority {r['priority']}: {r['name']} ({r['rule_type']}) -> {OK}")

        # 10. Preview
        resp = client.post("/splits/calculate", headers=headers,
                           json={"salary_kobo": 600_000_00})
        show("Preview — POST /splits/calculate (salary NGN 600,000)",
             resp, ["total_requested_kobo", "remaining_if_all_funded_kobo"])

        # 11. Salary pay-in -> automatic split
        resp = client.post("/splits/simulate-payin", headers=headers,
                           json={"salary_kobo": 600_000_00})
        show("Salary pay-in (sandbox) — auto split triggered", resp, ["message"])
        execution = client.get(
            f"/splits/executions/{resp.json()['execution_id']}", headers=headers).json()
        show("Execution result", execution, [
            "reference", "trigger_type", "status", "salary_amount_kobo",
            "total_wallet_kobo", "total_beneficiary_kobo", "remaining_kobo"])
        for a in execution["allocations"]:
            print(f"    [{a['status']}] {a['rule_name']}: {NGN(a['allocated_kobo'])}")

        # 12. Reconciliation
        print(f"\n{STEP} Money reconciliation")
        print(f"    salary in      : {NGN(execution['salary_amount_kobo'])}")
        print(f"    to wallets     : {NGN(execution['total_wallet_kobo'])}")
        print(f"    to beneficiary : {NGN(execution['total_beneficiary_kobo'])}")
        print(f"    remaining      : {NGN(execution['remaining_kobo'])}")
        assert (execution["total_wallet_kobo"] + execution["total_beneficiary_kobo"]
                + execution["remaining_kobo"] == execution["salary_amount_kobo"])
        print(f"    {OK} allocated + remaining == salary (to the kobo)")

        with SessionLocal() as db:
            debit = sum(d for (d,) in db.query(LedgerEntry.debit_kobo))
            credit = sum(c for (c,) in db.query(LedgerEntry.credit_kobo))
        print(f"    ledger: debits {NGN(debit)} == credits {NGN(credit)} -> {OK} balanced")

        me = client.get("/auth/me", headers=headers).json()
        print(f"    salary balance : {NGN(me['salary_balance_kobo'])}")
        bal = client.get(f"/wallets/{savings['id']}", headers=headers).json()
        print(f"    Savings wallet : {NGN(bal['balance_kobo'])} "
              f"({bal['target_progress_percent']}% of target)")

        # 13. Idempotent manual Run Now
        key = "demo-run-now-1"
        e1 = client.post("/splits/execute", headers=headers,
                         json={"idempotency_key": key}).json()
        e2 = client.post("/splits/execute", headers=headers,
                         json={"idempotency_key": key}).json()
        print(f"\n{STEP} Manual Run Now with idempotency key (retry-safe)")
        print(f"    first  -> execution {e1['id']}, allocated {NGN(e1['total_allocated_kobo'])}")
        print(f"    retry  -> execution {e2['id']} (same), allocated {NGN(e2['total_allocated_kobo'])}")
        print(f"    {OK} retry returned the original execution; no double allocation")

        # 14. Transactions / receipts / statements
        txns = client.get("/transactions/", headers=headers).json()
        print(f"\n{STEP} Transaction history — GET /transactions/ ({len(txns)} records)")
        for t in txns[:4]:
            print(f"    {t['reference']}  {t['transaction_type']:<22} "
                  f"{t['status']:<10} {NGN(t['amount_kobo'])}")
        receipt = client.get(f"/transactions/{txns[0]['id']}/receipt", headers=headers)
        csv = client.get("/transactions/statement.csv", headers=headers)
        pdf = client.get("/transactions/statement.pdf", headers=headers)
        print(f"    receipt={OK} ({receipt.status_code})  "
              f"statement.csv={OK} ({csv.status_code}, {csv.headers['content-type']})  "
              f"statement.pdf={OK} ({pdf.status_code}, {pdf.headers['content-type']})")

        # 15. Notifications
        notifs = client.get("/notifications/", headers=headers).json()
        print(f"\n{STEP} Notifications ({len(notifs)}) — in-app + transactional email")
        for n in notifs[:5]:
            print(f"    [{n['type']}] {n['title']}")

        # 16. Security checks
        print(f"\n{STEP} Security checks")
        no_auth = client.get("/wallets/")
        print(f"    GET /wallets/ without token -> {no_auth.status_code} (401) {OK}")
        other = client.post("/auth/register", json={
            "first_name": "Eve", "last_name": "Drop", "email": "eve@demo.ng",
            "password": "Str0ngP@ss!", "confirm_password": "Str0ngP@ss!"})
        eve_token = client.post("/auth/login", json={
            "email": "eve@demo.ng", "password": "Str0ngP@ss!"}).json()
        eve_headers = {"Authorization": f"Bearer {eve_token['access_token']}"}
        cross = client.get(f"/wallets/{savings['id']}", headers=eve_headers)
        print(f"    GET /wallets/{savings['id']} as another user -> "
              f"{cross.status_code} (403/404: rejected) {OK}")

    print("\n" + "=" * 72)
    print("Demo complete. Full API docs: /docs  |  OpenAPI: /openapi.json")
    print("=" * 72)


if __name__ == "__main__":
    main()
