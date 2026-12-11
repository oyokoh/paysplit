import uuid

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.models.split_execution import SplitAllocation, SplitExecution
from app.models.user import User
from app.schemas.split import (
    AllocationResponse,
    ExecutionResponse,
    SplitCalculationRequest,
    SplitExecuteRequest,
)
from app.security.dependencies import (
    require_email_verified,
    require_financial_eligibility,
)
from app.services.audit_service import log_action
from app.services.split_calculator import calculate_splits
from app.services.split_engine import (
    SplitExecutionError,
    execute_split,
    get_active_rules,
    reconcile_execution,
    record_salary_payin,
)

router = APIRouter(prefix="/splits", tags=["Salary Splitting"])


def _execution_response(db: Session, execution: SplitExecution) -> ExecutionResponse:
    allocations = db.scalars(
        select(SplitAllocation)
        .where(SplitAllocation.execution_id == execution.id)
        .order_by(SplitAllocation.priority, SplitAllocation.id)
    ).all()
    return ExecutionResponse(
        id=execution.id,
        reference=execution.reference,
        trigger_type=execution.trigger_type,
        status=execution.status,
        salary_amount_kobo=execution.salary_amount_kobo,
        total_allocated_kobo=execution.total_allocated_kobo,
        total_wallet_kobo=execution.total_wallet_kobo,
        total_beneficiary_kobo=execution.total_beneficiary_kobo,
        remaining_kobo=execution.remaining_kobo,
        source_transaction_id=execution.source_transaction_id,
        failure_reason=execution.failure_reason,
        allocations=[AllocationResponse.model_validate(a) for a in allocations],
        created_at=execution.created_at,
        updated_at=execution.updated_at,
    )


@router.post("/calculate")
def calculate_salary_split(
    data: SplitCalculationRequest,
    current_user: User = Depends(require_email_verified),
    db: Session = Depends(get_db),
):
    """Preview requested allocations against a hypothetical salary base."""
    rules = get_active_rules(db, current_user.id)
    try:
        return calculate_splits(data.salary_kobo, rules)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error))


@router.post("/execute", response_model=ExecutionResponse)
def run_now(
    data: SplitExecuteRequest,
    request: Request,
    current_user: User = Depends(require_financial_eligibility),
    db: Session = Depends(get_db),
):
    """Manual Run Now: split currently available unallocated salary funds.

    Safe to retry: pass the same idempotency_key to get the original
    execution back instead of allocating twice.
    """
    base = data.amount_kobo if data.amount_kobo is not None else current_user.salary_balance_kobo
    try:
        execution = execute_split(
            db, current_user,
            base_kobo=base,
            trigger_type="manual",
            idempotency_key=data.idempotency_key,
        )
    except SplitExecutionError as error:
        raise HTTPException(status_code=error.status_code, detail=error.message)
    log_action(db, action="split.executed_manual", user_id=current_user.id,
               resource_type="split_execution", resource_id=execution.id,
               ip_address=request.client.host if request.client else None)
    db.commit()
    return _execution_response(db, execution)


@router.get("/executions", response_model=list[ExecutionResponse])
def list_executions(
    current_user: User = Depends(require_email_verified),
    db: Session = Depends(get_db),
):
    executions = db.scalars(
        select(SplitExecution)
        .where(SplitExecution.user_id == current_user.id)
        .order_by(SplitExecution.created_at.desc())
        .limit(50)
    ).all()
    return [_execution_response(db, e) for e in executions]


@router.get("/executions/{execution_id}", response_model=ExecutionResponse)
def get_execution(
    execution_id: int,
    current_user: User = Depends(require_email_verified),
    db: Session = Depends(get_db),
):
    execution = db.scalar(
        select(SplitExecution).where(
            SplitExecution.id == execution_id,
            SplitExecution.user_id == current_user.id,
        )
    )
    if execution is None:
        raise HTTPException(status_code=404, detail="Execution not found")
    return _execution_response(db, execution)


@router.post("/executions/{execution_id}/reconcile", response_model=ExecutionResponse)
def reconcile(
    execution_id: int,
    current_user: User = Depends(require_financial_eligibility),
    db: Session = Depends(get_db),
):
    """Reconcile pending transfers against the provider before any retry."""
    try:
        execution = reconcile_execution(db, current_user, execution_id)
    except SplitExecutionError as error:
        raise HTTPException(status_code=error.status_code, detail=error.message)
    return _execution_response(db, execution)


@router.post("/simulate-payin")
def simulate_payin(
    data: SplitCalculationRequest,
    current_user: User = Depends(require_financial_eligibility),
    db: Session = Depends(get_db),
):
    """Sandbox-only: simulate a confirmed salary pay-in into the dedicated
    collection account. Exercises the exact production pay-in path
    (record -> auto-split). Disabled in production."""
    if settings.is_production:
        raise HTTPException(status_code=404, detail="Not found")
    try:
        txn, execution = record_salary_payin(
            db, current_user,
            amount_kobo=data.salary_kobo,
            provider_reference=f"sandbox-payin-{uuid.uuid4().hex}",
            source="simulated",
        )
    except SplitExecutionError as error:
        raise HTTPException(status_code=error.status_code, detail=error.message)
    return {
        "message": "Simulated salary pay-in recorded and split executed",
        "transaction_id": txn.id,
        "transaction_reference": txn.reference,
        "execution_id": execution.id if execution else None,
        "execution_status": execution.status if execution else None,
    }
