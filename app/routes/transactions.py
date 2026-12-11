import csv
import io
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import PlainTextResponse, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.transaction import Transaction
from app.models.user import User
from app.schemas.transaction import TransactionResponse
from app.security.dependencies import require_email_verified

router = APIRouter(prefix="/transactions", tags=["Transactions"])


def _filtered_query(
    user_id: int,
    *,
    transaction_type: str | None,
    txn_status: str | None,
    wallet_id: int | None,
    beneficiary_id: int | None,
    search: str | None,
    start_date: datetime | None,
    end_date: datetime | None,
):
    query = select(Transaction).where(Transaction.user_id == user_id)
    if transaction_type:
        query = query.where(Transaction.transaction_type == transaction_type)
    if txn_status:
        query = query.where(Transaction.status == txn_status)
    if wallet_id is not None:
        query = query.where(Transaction.wallet_id == wallet_id)
    if beneficiary_id is not None:
        query = query.where(Transaction.beneficiary_id == beneficiary_id)
    if search:
        like = f"%{search}%"
        query = query.where(
            (Transaction.reference.like(like))
            | (Transaction.description.like(like))
            | (Transaction.provider_reference.like(like))
        )
    if start_date:
        query = query.where(Transaction.created_at >= start_date)
    if end_date:
        query = query.where(Transaction.created_at <= end_date)
    return query.order_by(Transaction.created_at.desc())


@router.get("/", response_model=list[TransactionResponse])
def list_transactions(
    transaction_type: str | None = None,
    txn_status: str | None = None,
    wallet_id: int | None = None,
    beneficiary_id: int | None = None,
    search: str | None = None,
    start_date: datetime | None = None,
    end_date: datetime | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
    current_user: User = Depends(require_email_verified),
    db: Session = Depends(get_db),
):
    query = _filtered_query(
        current_user.id,
        transaction_type=transaction_type,
        txn_status=txn_status,
        wallet_id=wallet_id,
        beneficiary_id=beneficiary_id,
        search=search,
        start_date=start_date,
        end_date=end_date,
    ).limit(limit).offset(offset)
    return db.scalars(query).all()


@router.get("/statement.csv")
def download_statement_csv(
    transaction_type: str | None = None,
    txn_status: str | None = None,
    start_date: datetime | None = None,
    end_date: datetime | None = None,
    current_user: User = Depends(require_email_verified),
    db: Session = Depends(get_db),
):
    rows = _statement_rows(
        db, current_user,
        transaction_type=transaction_type, txn_status=txn_status,
        wallet_id=None, beneficiary_id=None, search=None,
        start_date=start_date, end_date=end_date,
    )
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow([
        "reference", "type", "status", "amount_ngn", "fee_ngn",
        "source", "destination", "description", "created_at",
    ])
    for txn in rows:
        writer.writerow([
            txn.reference, txn.transaction_type, txn.status,
            f"{txn.amount_kobo / 100:.2f}", f"{txn.fee_kobo / 100:.2f}",
            txn.source_account or "", txn.destination_account or "",
            txn.description or "", txn.created_at.isoformat(),
        ])
    return Response(
        buffer.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="paysplit-statement.csv"'},
    )


@router.get("/statement.pdf")
def download_statement_pdf(
    transaction_type: str | None = None,
    txn_status: str | None = None,
    start_date: datetime | None = None,
    end_date: datetime | None = None,
    current_user: User = Depends(require_email_verified),
    db: Session = Depends(get_db),
):
    from fpdf import FPDF

    rows = _statement_rows(
        db, current_user,
        transaction_type=transaction_type, txn_status=txn_status,
        wallet_id=None, beneficiary_id=None, search=None,
        start_date=start_date, end_date=end_date,
    )
    pdf = FPDF(orientation="L")
    pdf.add_page()
    pdf.set_font("Helvetica", "B", 14)
    pdf.cell(0, 10, "PaySplit Account Statement", new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", "", 10)
    pdf.cell(0, 8, f"Account holder: {current_user.full_name} ({current_user.email})",
             new_x="LMARGIN", new_y="NEXT")
    pdf.ln(4)
    pdf.set_font("Helvetica", "B", 9)
    headers = ["Reference", "Type", "Status", "Amount (NGN)", "Date"]
    widths = [55, 45, 30, 35, 45]
    for header, width in zip(headers, widths):
        pdf.cell(width, 8, header, border=1)
    pdf.ln()
    pdf.set_font("Helvetica", "", 9)
    for txn in rows:
        pdf.cell(widths[0], 7, txn.reference[:28], border=1)
        pdf.cell(widths[1], 7, txn.transaction_type[:24], border=1)
        pdf.cell(widths[2], 7, txn.status, border=1)
        pdf.cell(widths[3], 7, f"{txn.amount_kobo / 100:,.2f}", border=1)
        pdf.cell(widths[4], 7, txn.created_at.strftime("%Y-%m-%d %H:%M"), border=1)
        pdf.ln()
    return Response(
        bytes(pdf.output()),
        media_type="application/pdf",
        headers={"Content-Disposition": 'attachment; filename="paysplit-statement.pdf"'},
    )
@router.get("/{transaction_id}", response_model=TransactionResponse)
def get_transaction(
    transaction_id: int,
    current_user: User = Depends(require_email_verified),
    db: Session = Depends(get_db),
):
    txn = db.scalar(
        select(Transaction).where(
            Transaction.id == transaction_id,
            Transaction.user_id == current_user.id,
        )
    )
    if txn is None:
        raise HTTPException(status_code=404, detail="Transaction not found")
    return txn


@router.get("/{transaction_id}/receipt")
def get_receipt(
    transaction_id: int,
    current_user: User = Depends(require_email_verified),
    db: Session = Depends(get_db),
):
    """Downloadable receipt reflecting the authoritative transaction record."""
    txn = db.scalar(
        select(Transaction).where(
            Transaction.id == transaction_id,
            Transaction.user_id == current_user.id,
        )
    )
    if txn is None:
        raise HTTPException(status_code=404, detail="Transaction not found")
    lines = [
        "PaySplit Transaction Receipt",
        "=" * 40,
        f"Reference: {txn.reference}",
        f"Provider reference: {txn.provider_reference or '-'}",
        f"Type: {txn.transaction_type}",
        f"Status: {txn.status}",
        f"Amount: NGN {txn.amount_kobo / 100:,.2f}",
        f"Fee: NGN {txn.fee_kobo / 100:,.2f}",
        f"Source: {txn.source_account or '-'}",
        f"Destination: {txn.destination_account or '-'}",
        f"Description: {txn.description or '-'}",
        f"Date: {txn.created_at.isoformat()}",
    ]
    if txn.failure_reason:
        lines.append(f"Failure reason: {txn.failure_reason}")
    return PlainTextResponse(
        "\n".join(lines) + "\n",
        headers={
            "Content-Disposition": f'attachment; filename="receipt-{txn.reference}.txt"'
        },
    )


def _statement_rows(db: Session, current_user: User, **filters) -> list[Transaction]:
    query = _filtered_query(current_user.id, **filters)
    return db.scalars(query).all()


