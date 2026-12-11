from uuid import uuid4

from sqlalchemy.orm import Session

from app.models.transaction import Transaction


def record_split_simulation(
    db: Session,
    user_id: int,
    calculation: dict
):
    transactions = []

    for split in calculation["splits"]:
        transaction = Transaction(
            user_id=user_id,
            transaction_type="split_simulation",
            amount_kobo=split["amount_kobo"],
            status="simulated",
            reference=f"SIM-{uuid4().hex}",
            description=f"Simulated allocation: {split['name']}"
        )

        transactions.append(transaction)

    try:
        db.add_all(transactions)
        db.commit()

        for transaction in transactions:
            db.refresh(transaction)

    except Exception:
        db.rollback()
        raise

    return transactions