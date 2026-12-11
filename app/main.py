from fastapi import FastAPI

from app.database import Base, engine
from app.models import (
    User,
    Wallet,
    Beneficiary,
    SplitRule,
    Transaction
)

from app.routes.auth import router as auth_router
from app.routes.wallets import router as wallets_router
from app.routes.beneficiaries import router as beneficiaries_router
from app.routes.split_rules import router as split_rules_router
from app.routes.splits import router as splits_router
from app.routes.transactions import router as transactions_router


app = FastAPI(
    title="PaySplit API",
    description="An automatic salary splitting API.",
    version="1.0.0"
)


@app.on_event("startup")
def create_tables():
    Base.metadata.create_all(bind=engine)


app.include_router(auth_router)
app.include_router(wallets_router)
app.include_router(beneficiaries_router)
app.include_router(split_rules_router)
app.include_router(splits_router)
app.include_router(transactions_router)


@app.get("/")
def home():
    return {"message": "Welcome to PaySplit API"}