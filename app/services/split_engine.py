"""Split engine (FR-18, FR-19, FR-28).

Guarantees:
- A salary payment / pay cycle never triggers duplicate executions
  (unique source transaction + idempotency keys).
- Rules execute in priority order against the ORIGINAL salary base.
- A rule whose full amount is unavailable is SKIPPED, never partially
  fulfilled; later rules are still evaluated.
- External transfers carry deterministic idempotency references, so a
  retry can never pay a beneficiary twice.
- Uncertain (pending) transfers hold funds until reconciled; a confirmed
  failure reverses the hold instead of losing money.
- All money movement posts balanced double-entry ledger legs and updates
  cached balances in the same database transaction.
"""

import logging
import uuid
from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import settings
from app.models.beneficiary import Beneficiary
from app.models.split_execution import SplitAllocation, SplitExecution
from app.models.split_rule import SplitRule
from app.models.transaction import Transaction
from app.models.user import User
from app.models.wallet import Wallet
from app.security.crypto import decrypt_value, mask_account_number
from app.services import ledger_service
from app.services.notification_service import notify
from app.services.paystack_service import get_payment_provider
from app.services.split_calculator import order_rules, requested_amount

logger = logging.getLogger("paysplit.engine")


class SplitExecutionError(Exception):
    def __init__(self, message: str, status_code: int = 422):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def _lock_user(db: Session, user_id: int) -> User:
    """Re-read the user row with a row lock (no-op on SQLite) so concurrent
    executions serialize and can never double-allocate the same funds."""
    user = db.scalar(
        select(User).where(User.id == user_id).with_for_update()
    )
    if user is None:
        raise SplitExecutionError("User not found", 404)
    return user


def get_active_rules(db: Session, user_id: int) -> list[SplitRule]:
    rules = db.scalars(
        select(SplitRule).where(
            SplitRule.user_id == user_id,
            SplitRule.status == "active",
            SplitRule.is_active.is_(True),
        )
    ).all()
    return order_rules(list(rules))


def monthly_disbursed_kobo(db: Session, user_id: int) -> int:
    now = datetime.now(timezone.utc)
    total = db.scalar(
        select(func.coalesce(func.sum(Transaction.amount_kobo), 0)).where(
            Transaction.user_id == user_id,
            Transaction.transaction_type == "beneficiary_transfer",
            Transaction.status == "successful",
            Transaction.created_at >= now.replace(day=1, hour=0, minute=0, second=0, microsecond=0),
        )
    )
    return int(total or 0)


def _tier_limit_kobo(user: User) -> int:
    if user.kyc_tier >= 2:
        return settings.tier2_monthly_limit_kobo
    return settings.tier1_monthly_limit_kobo


def _check_eligibility(user: User) -> None:
    if not user.email_verified:
        raise SplitExecutionError("Email verification required", 403)
    if user.kyc_status != "approved":
        raise SplitExecutionError(
            "Identity verification (KYC) must be approved before splits can execute",
            403,
        )
    if user.salary_account_status != "active":
        raise SplitExecutionError("Salary account is not active", 403)


def _new_reference(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex}"


def _destination_name(db: Session, rule: SplitRule) -> tuple[str, str]:
    if rule.wallet_id is not None:
        wallet = db.get(Wallet, rule.wallet_id)
        return "wallet", wallet.name if wallet else "Deleted wallet"
    beneficiary = db.get(Beneficiary, rule.beneficiary_id)
    return "beneficiary", beneficiary.name if beneficiary else "Deleted beneficiary"


def execute_split(
    db: Session,
    user: User,
    *,
    base_kobo: int,
    trigger_type: str,
    source_transaction_id: int | None = None,
    idempotency_key: str | None = None,
    initiated_by_admin_id: int | None = None,
) -> SplitExecution:
    """Execute active rules against `base_kobo` of available salary funds.

    For automatic executions base_kobo is the confirmed salary payment.
    For manual Run Now it is the unallocated salary balance (or an explicit
    amount <= balance). Commits the session.
    """
    user = _lock_user(db, user.id)
    _check_eligibility(user)

    # --- Idempotent replay: return the original execution, never re-run. ---
    if idempotency_key:
        existing = db.scalar(
            select(SplitExecution).where(
                SplitExecution.idempotency_key == idempotency_key
            )
        )
        if existing:
            return existing
    if source_transaction_id is not None:
        existing = db.scalar(
            select(SplitExecution).where(
                SplitExecution.source_transaction_id == source_transaction_id
            )
        )
        if existing:
            return existing

    if base_kobo <= 0:
        raise SplitExecutionError("No eligible salary funds available to split", 422)
    if base_kobo > user.salary_balance_kobo:
        raise SplitExecutionError(
            "Requested amount exceeds available salary balance", 422
        )

    rules = get_active_rules(db, user.id)

    # --- Tier limit pre-check (external disbursements only). ---
    beneficiary_requested = sum(
        requested_amount(r, base_kobo) for r in rules if r.beneficiary_id is not None
    )
    if beneficiary_requested > 0:
        limit = _tier_limit_kobo(user)
        if monthly_disbursed_kobo(db, user.id) + beneficiary_requested > limit:
            raise SplitExecutionError(
                f"Monthly disbursement limit of NGN {limit / 100:,.2f} would be exceeded",
                422,
            )

    execution = SplitExecution(
        user_id=user.id,
        reference=_new_reference("SPL"),
        trigger_type=trigger_type,
        status="pending",
        salary_amount_kobo=base_kobo,
        source_transaction_id=source_transaction_id,
        idempotency_key=idempotency_key,
        initiated_by_admin_id=initiated_by_admin_id,
    )
    db.add(execution)
    db.flush()

    provider = get_payment_provider()
    remaining = base_kobo
    total_wallet = 0
    total_beneficiary = 0
    outcomes: list[str] = []

    for rule in rules:
        dest_type, dest_name = _destination_name(db, rule)
        requested = requested_amount(rule, base_kobo)
        allocation = SplitAllocation(
            execution_id=execution.id,
            split_rule_id=rule.id,
            rule_name=rule.name,
            destination_type=dest_type,
            destination_name=dest_name,
            priority=rule.priority,
            requested_kobo=requested,
            allocated_kobo=0,
            available_kobo=remaining,
            status="skipped",
        )
        db.add(allocation)

        if requested > remaining:
            allocation.status = "skipped"
            allocation.reason = "insufficient_funds"
            outcomes.append("skipped")
            continue

        if rule.wallet_id is not None:
            wallet = db.get(Wallet, rule.wallet_id)
            if wallet is None or not wallet.is_active:
                allocation.status = "failed"
                allocation.reason = "destination_unavailable"
                outcomes.append("failed")
                continue
            balance_before = user.salary_balance_kobo
            txn = Transaction(
                user_id=user.id,
                transaction_type="wallet_allocation",
                amount_kobo=requested,
                status="successful",
                reference=_new_reference("TXN"),
                description=f"Salary split allocation: {rule.name} -> {wallet.name}",
                source_account=f"Salary account {user.salary_account_number or ''}".strip(),
                destination_account=f"Wallet: {wallet.name}",
                wallet_id=wallet.id,
                split_rule_id=rule.id,
                split_execution_id=execution.id,
                balance_before_kobo=balance_before,
                balance_after_kobo=balance_before - requested,
            )
            db.add(txn)
            db.flush()
            ledger_service.post_legs(
                db, user_id=user.id, transaction_id=txn.id,
                debit=(ledger_service.SALARY, user.id),
                credit=(ledger_service.WALLET, wallet.id),
                amount_kobo=requested,
            )
            user.salary_balance_kobo -= requested
            wallet.balance_kobo += requested
            allocation.status = "successful"
            allocation.allocated_kobo = requested
            allocation.transaction_id = txn.id
            remaining -= requested
            total_wallet += requested
            outcomes.append("successful")

        else:
            beneficiary = db.get(Beneficiary, rule.beneficiary_id)
            if beneficiary is None or not beneficiary.is_active:
                allocation.status = "failed"
                allocation.reason = "destination_unavailable"
                outcomes.append("failed")
                continue
            account_number = decrypt_value(beneficiary.account_number_encrypted)
            transfer_key = f"{execution.reference}:{rule.id}"
            balance_before = user.salary_balance_kobo
            txn = Transaction(
                user_id=user.id,
                transaction_type="beneficiary_transfer",
                amount_kobo=requested,
                status="pending",
                reference=_new_reference("TXN"),
                provider_reference=transfer_key,
                idempotency_key=transfer_key,
                description=f"Salary split transfer: {rule.name} -> {beneficiary.name}",
                source_account=f"Salary account {user.salary_account_number or ''}".strip(),
                destination_account=(
                    f"{beneficiary.bank_name} {mask_account_number(account_number)}"
                ),
                beneficiary_id=beneficiary.id,
                split_rule_id=rule.id,
                split_execution_id=execution.id,
                balance_before_kobo=balance_before,
                balance_after_kobo=balance_before - requested,
            )
            db.add(txn)
            db.flush()

            result = provider.initiate_transfer(
                amount_kobo=requested,
                account_number=account_number,
                bank_code=beneficiary.bank_code,
                name=beneficiary.name,
                reference=transfer_key,
                narration=beneficiary.narration or f"PaySplit split {execution.reference}",
            )

            if result.status == "successful":
                ledger_service.post_legs(
                    db, user_id=user.id, transaction_id=txn.id,
                    debit=(ledger_service.SALARY, user.id),
                    credit=(ledger_service.BENEFICIARY, beneficiary.id),
                    amount_kobo=requested,
                )
                user.salary_balance_kobo -= requested
                txn.status = "successful"
                allocation.status = "successful"
                allocation.allocated_kobo = requested
                allocation.transaction_id = txn.id
                remaining -= requested
                total_beneficiary += requested
                outcomes.append("successful")
                notify(
                    db, user,
                    type="disbursement_receipt",
                    title="Transfer completed",
                    body=(
                        f"NGN {requested / 100:,.2f} was sent to {beneficiary.name} "
                        f"({beneficiary.bank_name} {mask_account_number(account_number)}). "
                        f"Reference: {txn.reference}"
                    ),
                )
            elif result.status == "failed":
                txn.status = "failed"
                txn.failure_reason = result.message
                allocation.status = "failed"
                allocation.reason = "transfer_failed"
                allocation.transaction_id = txn.id
                outcomes.append("failed")
                notify(
                    db, user,
                    type="transfer_failed",
                    title="Transfer failed",
                    body=(
                        f"The transfer of NGN {requested / 100:,.2f} to {beneficiary.name} "
                        f"failed: {result.message}. The funds remain in your salary account."
                    ),
                )
            else:  # pending / uncertain -> hold funds until reconciled
                ledger_service.post_legs(
                    db, user_id=user.id, transaction_id=txn.id,
                    debit=(ledger_service.SALARY, user.id),
                    credit=(ledger_service.BENEFICIARY, beneficiary.id),
                    amount_kobo=requested,
                )
                user.salary_balance_kobo -= requested
                txn.failure_reason = result.message
                allocation.status = "pending"
                allocation.reason = "awaiting_provider_confirmation"
                allocation.transaction_id = txn.id
                remaining -= requested
                outcomes.append("pending")

    execution.total_wallet_kobo = total_wallet
    execution.total_beneficiary_kobo = total_beneficiary
    execution.total_allocated_kobo = total_wallet + total_beneficiary
    execution.remaining_kobo = remaining
    execution.status = _execution_status(outcomes)
    db.flush()

    notify(
        db, user,
        type="split_summary",
        title="Salary split completed",
        body=(
            f"Your salary split {execution.reference} finished with status "
            f"'{execution.status}'. Allocated NGN "
            f"{execution.total_allocated_kobo / 100:,.2f}; remaining in your salary "
            f"account: NGN {remaining / 100:,.2f}."
        ),
    )
    logger.info(
        "split executed execution=%s user_id=%s status=%s allocated=%s remaining=%s",
        execution.reference, user.id, execution.status,
        execution.total_allocated_kobo, remaining,
    )
    db.commit()
    db.refresh(execution)
    return execution


def _execution_status(outcomes: list[str]) -> str:
    if not outcomes:
        return "successful"  # no active rules: salary simply remains
    if all(o == "successful" for o in outcomes):
        return "successful"
    if any(o == "pending" for o in outcomes) and not any(
        o in ("failed", "skipped") for o in outcomes
    ):
        return "pending"
    if any(o == "successful" for o in outcomes):
        return "partially_completed"
    if any(o == "pending" for o in outcomes):
        return "pending"
    return "failed"


def record_salary_payin(
    db: Session,
    user: User,
    *,
    amount_kobo: int,
    provider_reference: str,
    source: str = "provider_webhook",
    initiated_by_admin_id: int | None = None,
    idempotency_key: str | None = None,
) -> tuple[Transaction, SplitExecution | None]:
    """Record a confirmed salary pay-in and auto-execute the split.

    Idempotent on provider_reference: duplicate provider events never
    create duplicate credits or executions (FR-07, FR-28).
    """
    if amount_kobo <= 0:
        raise SplitExecutionError("Pay-in amount must be greater than zero", 422)

    existing = db.scalar(
        select(Transaction).where(
            Transaction.provider_reference == provider_reference
        )
    )
    if existing:
        execution = db.scalar(
            select(SplitExecution).where(
                SplitExecution.source_transaction_id == existing.id
            )
        )
        return existing, execution

    user = _lock_user(db, user.id)
    balance_before = user.salary_balance_kobo
    txn = Transaction(
        user_id=user.id,
        transaction_type="salary_received",
        amount_kobo=amount_kobo,
        status="successful",
        reference=_new_reference("SAL"),
        provider_reference=provider_reference,
        idempotency_key=idempotency_key or provider_reference,
        description=f"Salary received ({source})",
        source_account="Employer payroll",
        destination_account=f"Salary account {user.salary_account_number or ''}".strip(),
        balance_before_kobo=balance_before,
        balance_after_kobo=balance_before + amount_kobo,
    )
    db.add(txn)
    db.flush()
    ledger_service.post_legs(
        db, user_id=user.id, transaction_id=txn.id,
        debit=(ledger_service.EXTERNAL, 0),
        credit=(ledger_service.SALARY, user.id),
        amount_kobo=amount_kobo,
    )
    user.salary_balance_kobo += amount_kobo

    notify(
        db, user,
        type="salary_received",
        title="Salary received",
        body=(
            f"NGN {amount_kobo / 100:,.2f} was received into your salary account. "
            f"Reference: {txn.reference}"
        ),
    )

    execution = None
    if user.email_verified and user.kyc_status == "approved" and user.salary_account_status == "active":
        trigger = "admin_test" if initiated_by_admin_id else "automatic"
        execution = execute_split(
            db, user,
            base_kobo=amount_kobo,
            trigger_type=trigger,
            source_transaction_id=txn.id,
            initiated_by_admin_id=initiated_by_admin_id,
        )
    else:
        db.commit()
        db.refresh(txn)

    return txn, execution


def reconcile_execution(db: Session, user: User, execution_id: int) -> SplitExecution:
    """Reconcile pending transfers of an execution against the provider.

    Confirmed success -> transaction successful. Confirmed failure ->
    funds are returned via a reversal (never silently overwritten).
    """
    execution = db.scalar(
        select(SplitExecution).where(
            SplitExecution.id == execution_id, SplitExecution.user_id == user.id
        )
    )
    if execution is None:
        raise SplitExecutionError("Execution not found", 404)

    provider = get_payment_provider()
    pending_txns = db.scalars(
        select(Transaction).where(
            Transaction.split_execution_id == execution.id,
            Transaction.status == "pending",
        )
    ).all()

    user = _lock_user(db, user.id)
    for txn in pending_txns:
        result = provider.verify_transfer(txn.provider_reference or txn.reference)
        allocation = db.scalar(
            select(SplitAllocation).where(
                SplitAllocation.transaction_id == txn.id
            )
        )
        if result.status == "successful":
            txn.status = "successful"
            txn.failure_reason = None
            if allocation:
                allocation.status = "successful"
                allocation.allocated_kobo = txn.amount_kobo
                allocation.reason = None
        elif result.status == "failed":
            # Reverse the hold: return funds to the salary account.
            reversal = Transaction(
                user_id=user.id,
                transaction_type="reversal",
                amount_kobo=txn.amount_kobo,
                status="successful",
                reference=_new_reference("REV"),
                description=f"Reversal of {txn.reference}: provider confirmed failure",
                source_account=txn.destination_account,
                destination_account=txn.source_account,
                beneficiary_id=txn.beneficiary_id,
                split_rule_id=txn.split_rule_id,
                split_execution_id=execution.id,
                balance_before_kobo=user.salary_balance_kobo,
                balance_after_kobo=user.salary_balance_kobo + txn.amount_kobo,
            )
            db.add(reversal)
            db.flush()
            ledger_service.post_legs(
                db, user_id=user.id, transaction_id=reversal.id,
                debit=(ledger_service.BENEFICIARY, txn.beneficiary_id or 0),
                credit=(ledger_service.SALARY, user.id),
                amount_kobo=txn.amount_kobo,
            )
            user.salary_balance_kobo += txn.amount_kobo
            txn.status = "reversed"
            txn.failure_reason = result.message
            if allocation:
                allocation.status = "failed"
                allocation.allocated_kobo = 0
                allocation.reason = "transfer_failed_reversed"
            notify(
                db, user,
                type="transfer_failed",
                title="Transfer failed",
                body=(
                    f"The transfer of NGN {txn.amount_kobo / 100:,.2f} was confirmed "
                    f"failed by the provider. The funds have been returned to your "
                    f"salary account."
                ),
            )

    # Recompute execution totals/status from allocations.
    allocations = db.scalars(
        select(SplitAllocation).where(SplitAllocation.execution_id == execution.id)
    ).all()
    execution.total_wallet_kobo = sum(
        a.allocated_kobo for a in allocations
        if a.status == "successful" and a.destination_type == "wallet"
    )
    execution.total_beneficiary_kobo = sum(
        a.allocated_kobo for a in allocations
        if a.status == "successful" and a.destination_type == "beneficiary"
    )
    execution.total_allocated_kobo = (
        execution.total_wallet_kobo + execution.total_beneficiary_kobo
    )
    # Remaining = base minus everything still committed (successful + pending).
    committed = sum(
        a.requested_kobo for a in allocations if a.status in ("successful", "pending")
    )
    execution.remaining_kobo = execution.salary_amount_kobo - committed
    execution.status = _execution_status([a.status for a in allocations])
    db.commit()
    db.refresh(execution)
    return execution
