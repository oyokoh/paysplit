"""Split engine money guarantees: reconciliation, idempotency, ledger, no double-run."""
import re

from tests.helpers import (
    create_beneficiary,
    create_rule,
    create_wallet,
    make_verified_user,
)

from app.database import SessionLocal
from app.models.ledger import LedgerEntry
from app.services.split_engine import record_salary_payin


def _ledger_balanced():
    with SessionLocal() as db:
        debit = db.query(LedgerEntry).with_entities(
            LedgerEntry.debit_kobo
        ).all()
        credit = db.query(LedgerEntry).with_entities(
            LedgerEntry.credit_kobo
        ).all()
    return sum(d[0] for d in debit) == sum(c[0] for c in credit)


def test_full_split_reconciles_to_the_kobo(client):
    headers, _ = make_verified_user(client)
    wallet = create_wallet(client, headers, name="Savings")
    ben = create_beneficiary(client, headers)
    create_rule(client, headers, wallet_id=wallet["id"], rule_type="percentage",
                percentage=10, priority=1, name="Save 10%")
    create_rule(client, headers, beneficiary_id=ben["id"], rule_type="fixed",
                amount_kobo=100_000_00, priority=2, name="Mum allowance")

    resp = client.post("/splits/simulate-payin", headers=headers,
                       json={"salary_kobo": 600_000_00})
    assert resp.status_code == 200, resp.text
    execution = client.get(
        f"/splits/executions/{resp.json()['execution_id']}", headers=headers
    ).json()

    # Money reconciles exactly: 10% of ORIGINAL 600k = 60k + 100k fixed.
    assert execution["total_wallet_kobo"] == 60_000_00
    assert execution["total_beneficiary_kobo"] == 100_000_00
    assert execution["total_allocated_kobo"] == 160_000_00
    assert execution["remaining_kobo"] == 440_000_00
    assert (execution["total_allocated_kobo"] + execution["remaining_kobo"]
            == execution["salary_amount_kobo"])

    # Balances match the execution.
    me = client.get("/auth/me", headers=headers).json()
    assert me["salary_balance_kobo"] == 440_000_00
    got = client.get(f"/wallets/{wallet['id']}", headers=headers).json()
    assert got["balance_kobo"] == 60_000_00

    assert execution["status"] == "successful"
    assert _ledger_balanced()


def test_percentage_uses_original_salary_not_running_balance(client):
    headers, _ = make_verified_user(client)
    wallet1 = create_wallet(client, headers, name="First")
    wallet2 = create_wallet(client, headers, name="Second")
    create_rule(client, headers, wallet_id=wallet1["id"], rule_type="fixed",
                amount_kobo=300_000_00, priority=1, name="First")
    create_rule(client, headers, wallet_id=wallet2["id"], rule_type="percentage",
                percentage=10, priority=2, name="Second")

    resp = client.post("/splits/simulate-payin", headers=headers,
                       json={"salary_kobo": 600_000_00})
    execution = client.get(f"/splits/executions/{resp.json()['execution_id']}",
                           headers=headers).json()
    # 10% of 600,000 (original), NOT 10% of 300,000 (running balance).
    second = next(a for a in execution["allocations"] if a["rule_name"] == "Second")
    assert second["allocated_kobo"] == 60_000_00
    assert _ledger_balanced()


def test_insufficient_funds_skips_whole_rule_never_partial(client):
    headers, _ = make_verified_user(client)
    wallet = create_wallet(client, headers)
    ben = create_beneficiary(client, headers)
    create_rule(client, headers, wallet_id=wallet["id"], rule_type="fixed",
                amount_kobo=30_000_00, priority=1)
    create_rule(client, headers, beneficiary_id=ben["id"], rule_type="fixed",
                amount_kobo=100_000_00, priority=2)  # > salary

    resp = client.post("/splits/simulate-payin", headers=headers,
                       json={"salary_kobo": 50_000_00})
    execution = client.get(f"/splits/executions/{resp.json()['execution_id']}",
                           headers=headers).json()

    skipped = next(a for a in execution["allocations"]
                   if a["destination_type"] == "beneficiary")
    assert skipped["status"] == "skipped"
    assert skipped["allocated_kobo"] == 0
    assert "insufficient" in (skipped["reason"] or "").lower()
    # First rule fully funded, skipped one never partially paid.
    funded = next(a for a in execution["allocations"]
                  if a["destination_type"] == "wallet")
    assert funded["allocated_kobo"] == 30_000_00
    assert execution["remaining_kobo"] == 20_000_00
    assert execution["status"] == "partially_completed"
    assert _ledger_balanced()


def test_rounding_half_up_and_remainder_stays(client):
    headers, _ = make_verified_user(client)
    wallet = create_wallet(client, headers)
    create_rule(client, headers, wallet_id=wallet["id"], rule_type="percentage",
                percentage=33.33, priority=1)

    resp = client.post("/splits/simulate-payin", headers=headers,
                       json={"salary_kobo": 100_001})
    execution = client.get(f"/splits/executions/{resp.json()['execution_id']}",
                           headers=headers).json()
    # 100,001 * 33.33% = 33,330.33 -> 33,330 kobo; remainder untouched.
    assert execution["total_allocated_kobo"] == 33_330
    assert execution["remaining_kobo"] == 100_001 - 33_330
    assert _ledger_balanced()


def test_manual_run_now_idempotent_never_pays_twice(client):
    headers, _ = make_verified_user(client)
    wallet = create_wallet(client, headers)
    create_rule(client, headers, wallet_id=wallet["id"], rule_type="percentage",
                percentage=10)

    resp = client.post("/splits/simulate-payin", headers=headers,
                       json={"salary_kobo": 200_000_00})
    assert resp.status_code == 200
    balance_after_payin = client.get("/auth/me", headers=headers).json()

    key = "run-now-retry-001"
    first = client.post("/splits/execute", headers=headers,
                        json={"idempotency_key": key}).json()
    second = client.post("/splits/execute", headers=headers,
                         json={"idempotency_key": key}).json()

    # Same execution returned; nothing double-allocated. Run Now splits the
    # unallocated remainder (180,000), so the 10% rule allocates 18,000.
    assert first["id"] == second["id"]
    assert first["total_allocated_kobo"] == second["total_allocated_kobo"] == 18_000_00

    me = client.get("/auth/me", headers=headers).json()
    assert me["salary_balance_kobo"] == balance_after_payin["salary_balance_kobo"] - 18_000_00
    got = client.get(f"/wallets/{wallet['id']}", headers=headers).json()
    # 20,000 from the automatic split + 18,000 from the manual run.
    assert got["balance_kobo"] == 38_000_00
    assert _ledger_balanced()


def test_duplicate_provider_payin_never_double_credits(client):
    """Webhook replay: the same provider reference is a no-op (FR-28)."""
    headers, user_id = make_verified_user(client)
    create_wallet(client, headers)
    with SessionLocal() as db:
        from app.models.user import User

        user = db.get(User, user_id)
        txn1, exec1 = record_salary_payin(
            db, user, amount_kobo=300_000_00, provider_reference="PAYSTACK-dup-1"
        )
        first_balance = user.salary_balance_kobo
        txn2, exec2 = record_salary_payin(
            db, user, amount_kobo=300_000_00, provider_reference="PAYSTACK-dup-1"
        )
    assert txn1.id == txn2.id and exec1.id == exec2.id
    assert first_balance == 300_000_00  # credited exactly once
    assert _ledger_balanced()


def test_execute_rejects_amount_over_balance(client):
    headers, _ = make_verified_user(client)
    create_wallet(client, headers)
    client.post("/splits/simulate-payin", headers=headers,
                json={"salary_kobo": 100_000_00})
    resp = client.post("/splits/execute", headers=headers,
                       json={"amount_kobo": 500_000_00})
    assert resp.status_code == 422


def test_execute_with_no_rules_leaves_salary_intact(client):
    headers, _ = make_verified_user(client)
    resp = client.post("/splits/simulate-payin", headers=headers,
                       json={"salary_kobo": 100_000_00})
    assert resp.status_code == 200
    assert resp.json()["execution_id"] is None or resp.json()["execution_status"]
    me = client.get("/auth/me", headers=headers).json()
    assert me["salary_balance_kobo"] == 100_000_00
    assert _ledger_balanced()


def test_wallet_to_salary_transfer_and_back(client):
    headers, _ = make_verified_user(client)
    wallet = create_wallet(client, headers)
    create_rule(client, headers, wallet_id=wallet["id"], rule_type="percentage",
                percentage=50)
    client.post("/splits/simulate-payin", headers=headers,
                json={"salary_kobo": 100_000_00})
    assert client.get(f"/wallets/{wallet['id']}",
                      headers=headers).json()["balance_kobo"] == 50_000_00

    key = "move-back-001"
    resp = client.post(f"/wallets/{wallet['id']}/transfer-to-salary", headers=headers,
                       json={"amount_kobo": 20_000_00, "idempotency_key": key})
    assert resp.status_code == 200
    assert client.get(f"/wallets/{wallet['id']}",
                      headers=headers).json()["balance_kobo"] == 30_000_00
    assert client.get("/auth/me", headers=headers).json()["salary_balance_kobo"] == 70_000_00

    # Idempotent retry: same key -> no second debit.
    client.post(f"/wallets/{wallet['id']}/transfer-to-salary", headers=headers,
                json={"amount_kobo": 20_000_00, "idempotency_key": key})
    assert client.get(f"/wallets/{wallet['id']}",
                      headers=headers).json()["balance_kobo"] == 30_000_00

    # Overdraft blocked.
    resp = client.post(f"/wallets/{wallet['id']}/transfer-to-salary", headers=headers,
                       json={"amount_kobo": 999_000_00})
    assert resp.status_code == 422
    assert _ledger_balanced()


def test_priority_and_tiebreak_order(client):
    headers, _ = make_verified_user(client)
    w1 = create_wallet(client, headers, name="Low")
    w2 = create_wallet(client, headers, name="High")
    w3 = create_wallet(client, headers, name="TieA")
    w4 = create_wallet(client, headers, name="TieB")
    create_rule(client, headers, wallet_id=w1["id"], rule_type="fixed",
                amount_kobo=10_000, priority=5, name="Low")
    create_rule(client, headers, wallet_id=w2["id"], rule_type="fixed",
                amount_kobo=20_000, priority=1, name="High")
    create_rule(client, headers, wallet_id=w3["id"], rule_type="fixed",
                amount_kobo=30_000, priority=2, name="TieA")
    create_rule(client, headers, wallet_id=w4["id"], rule_type="fixed",
                amount_kobo=40_000, priority=2, name="TieB")

    resp = client.post("/splits/calculate", headers=headers,
                       json={"salary_kobo": 500_000})
    splits = resp.json()["splits"]
    assert [s["name"] for s in splits] == ["High", "TieA", "TieB", "Low"]
    assert resp.json()["exceeds_salary"] is False


def test_paused_rule_not_executed(client):
    headers, _ = make_verified_user(client)
    wallet = create_wallet(client, headers)
    rule = create_rule(client, headers, wallet_id=wallet["id"],
                       rule_type="percentage", percentage=50)
    client.patch(f"/split-rules/{rule['id']}", headers=headers,
                 json={"status": "paused"})

    resp = client.post("/splits/simulate-payin", headers=headers,
                       json={"salary_kobo": 100_000_00})
    me = client.get("/auth/me", headers=headers).json()
    assert me["salary_balance_kobo"] == 100_000_00  # untouched
    got = client.get(f"/wallets/{wallet['id']}", headers=headers).json()
    assert got["balance_kobo"] == 0


def test_receipt_statement_csv_and_pdf(client):
    headers, _ = make_verified_user(client)
    wallet = create_wallet(client, headers)
    create_rule(client, headers, wallet_id=wallet["id"], rule_type="percentage",
                percentage=10)
    resp = client.post("/splits/simulate-payin", headers=headers,
                       json={"salary_kobo": 100_000_00})
    execution_id = resp.json()["execution_id"]

    txns = client.get("/transactions/", headers=headers).json()
    assert len(txns) >= 2  # salary received + wallet allocation
    txn_id = txns[0]["id"]

    receipt = client.get(f"/transactions/{txn_id}/receipt", headers=headers)
    assert receipt.status_code == 200

    csv = client.get("/transactions/statement.csv", headers=headers)
    assert csv.status_code == 200 and "text/csv" in csv.headers["content-type"]

    pdf = client.get("/transactions/statement.pdf", headers=headers)
    assert pdf.status_code == 200 and pdf.headers["content-type"] == "application/pdf"


def test_transaction_filters(client):
    headers, _ = make_verified_user(client)
    wallet = create_wallet(client, headers)
    ben = create_beneficiary(client, headers)
    create_rule(client, headers, wallet_id=wallet["id"], rule_type="percentage",
                percentage=10, priority=1)
    create_rule(client, headers, beneficiary_id=ben["id"], rule_type="fixed",
                amount_kobo=50_000_00, priority=2)
    client.post("/splits/simulate-payin", headers=headers,
                json={"salary_kobo": 500_000_00})

    salary = client.get("/transactions/", headers=headers,
                        params={"transaction_type": "salary_received"}).json()
    assert salary and all(t["transaction_type"] == "salary_received" for t in salary)

    transfers = client.get("/transactions/", headers=headers,
                           params={"transaction_type": "beneficiary_transfer"}).json()
    assert all(t["transaction_type"] == "beneficiary_transfer" for t in transfers)


def test_notifications_raised_for_split_events(client):
    headers, _ = make_verified_user(client)
    wallet = create_wallet(client, headers)
    create_rule(client, headers, wallet_id=wallet["id"], rule_type="percentage",
                percentage=10)
    client.post("/splits/simulate-payin", headers=headers,
                json={"salary_kobo": 100_000_00})

    notifs = client.get("/notifications/", headers=headers).json()
    types = {n["type"] for n in notifs}
    assert "salary_received" in types
    assert "split_completed" in types or "wallet_funded" in types or len(notifs) >= 2


def test_second_payin_splits_again_without_double_run(client):
    """Two distinct pay cycles each split once, exactly their own amount."""
    headers, _ = make_verified_user(client)
    wallet = create_wallet(client, headers)
    create_rule(client, headers, wallet_id=wallet["id"], rule_type="percentage",
                percentage=10)

    r1 = client.post("/splits/simulate-payin", headers=headers,
                     json={"salary_kobo": 100_000_00})
    r2 = client.post("/splits/simulate-payin", headers=headers,
                     json={"salary_kobo": 200_000_00})
    assert r1.status_code == r2.status_code == 200

    executions = client.get("/splits/executions", headers=headers).json()
    assert len(executions) == 2
    assert {e["salary_amount_kobo"] for e in executions} == {100_000_00, 200_000_00}

    # Wallet got 10% + 10% of the two salaries; salary holds 90% + 90%.
    assert client.get(f"/wallets/{wallet['id']}",
                      headers=headers).json()["balance_kobo"] == 30_000_00
    assert client.get("/auth/me", headers=headers).json()["salary_balance_kobo"] == 270_000_00
    assert _ledger_balanced()
