# PaySplit API

**Automatic salary splitting backend** — users receive salary into a dedicated
collection account, and PaySplit routes it to savings wallets and beneficiaries
according to priority-ordered rules, executed automatically every pay cycle.

Built for the Talent Nation PaySplit backend assessment. FastAPI + SQLAlchemy 2 +
PostgreSQL (Neon) in production, SQLite in development. All money is handled as
**integer kobo** with a **double-entry ledger**; every execution is **idempotent**.

---

## Quick start

```bash
# 1. Install (Python 3.12+)
pip install -e .            # or: uv pip install -e .

# 2. Configure
cp .env.example .env        # defaults work out of the box (SQLite, sandbox providers)

# 3. Run
uvicorn app.main:app --reload --port 8000
```

- **Swagger UI:** http://localhost:8000/docs
- **OpenAPI spec:** http://localhost:8000/openapi.json
- **Health:** http://localhost:8000/health

Tables are created automatically on startup (`Base.metadata.create_all`).

### Run the tests

```bash
python -m pytest -q          # 45 tests — auth, CRUD ownership, money guarantees
```

### Run the end-to-end demo

```bash
python demo.py               # full walkthrough with narrated output (demo_output.txt)
```

---

## The happy path (how a user uses PaySplit)

| Step | Endpoint | What happens |
|------|----------|--------------|
| 1 | `POST /auth/register` | Sign up; email verification token issued (email in prod, response body in sandbox) |
| 2 | `POST /auth/verify-email` | Verify. **Most endpoints now unlock** |
| 3 | `POST /auth/login` | JWT access token (15 min) + rotating refresh token |
| 4 | `PATCH /auth/me` | Profile: country, phone, expected salary day (1–31) |
| 5 | `POST /kyc/verify` | NIN/BVN + liveness via Dojah (sandbox provider in demo mode). **Disbursement blocked until approved** |
| 6 | — | On KYC approval a **dedicated virtual salary collection account** is provisioned |
| 7 | `POST /wallets`, `POST /beneficiaries`, `POST /split-rules` | Configure destinations and rules (fixed and/or percentage, priority 1–10) |
| 8 | `POST /webhooks/paystack` (or `POST /splits/simulate-payin` in sandbox) | Salary lands in the collection account → **automatic split executes** |
| 9 | `GET /transactions`, `/transactions/{id}/receipt`, `/transactions/statement.csv|.pdf` | History, receipts, statements |
| 10 | `POST /splits/execute` | Manual **Run Now** (idempotent — safe to retry) |

Money only ever moves **from the collection account** — PaySplit never debits a
user's external bank.

---

## Architecture

```
app/
├── main.py               FastAPI app, middleware wiring, admin seeding, health
├── config.py             Pydantic Settings; production secret validation
├── database.py           Engine/session, get_db, UTCDateTime type
├── middleware.py         Security headers, per-IP rate limiting, 1 MiB body cap
├── models/               User, Wallet, Beneficiary, SplitRule, Transaction,
│                         LedgerEntry, SplitExecution/Allocation, RefreshToken, AuthToken
├── schemas/              Pydantic request/response models (all inputs validated)
├── security/             Argon2 hashing, JWT issue/decode, ownership dependencies
├── services/
│   ├── split_engine.py       The core: pay-in recording, execution, reconciliation
│   ├── split_calculator.py   Amounts (percentage of ORIGINAL salary, ROUND_HALF_UP)
│   ├── ledger_service.py     Double-entry posting + balance verification
│   ├── paystack_service.py   Paystack dedicated virtual accounts / transfers / webhooks
│   ├── kyc_service.py        Dojah KYC; labelled sandbox provider when keys absent
│   ├── account_service.py    Dedicated salary account provisioning
│   ├── notification_service.py  In-app + transactional email (SMTP)
│   └── audit_service.py      Audit log for every sensitive action
└── routes/               auth, kyc, wallets, beneficiaries, split_rules, splits,
                          transactions, dashboard, notifications, webhooks, admin
```

### Money guarantees (the interesting part)

1. **Exact reconciliation.** Every execution satisfies
   `allocated + remaining == salary` to the kobo. Wallet/beneficiary/salary
   balances are derived from committed transactions only.
2. **Double-entry ledger.** Every money movement posts balanced debit/credit
   legs (`LedgerEntry`). Sum(debits) == sum(credits) is checked by tests after
   every scenario.
3. **Percentage rules use the ORIGINAL salary** as the base — never a reduced
   running balance (FR-15). A 10% rule against ₦600,000 allocates ₦60,000 even
   if an earlier fixed rule already took most of it.
4. **Rounding** is `ROUND_HALF_UP` to the kobo, applied consistently; remainders
   stay in the salary account.
5. **Insufficient funds → skip, never partial** (FR-19). The rule is recorded as
   `Skipped — Insufficient Funds`; execution becomes `Partially Completed`.
6. **Idempotent transfers.** Provider transfer references are deterministic per
   allocation; `record_salary_payin` is idempotent on provider reference (webhook
   replays are no-ops); manual runs accept `idempotency_key` — a retry returns
   the original execution instead of paying twice.
7. **Never double-runs per pay cycle.** An execution exists once per source
   transaction; duplicate provider events return the existing execution. The
   automatic split triggers only on a *confirmed pay-in*, never on the calendar
   date alone (salary day is clamped to the month's last day).
8. **Failures/delays.** Transfers can land `pending`; `POST
   /splits/executions/{id}/reconcile` re-checks with the provider, marks
   successes, and reverses wallet legs of failed transfers before any retry.

### Security

- Argon2id password hashing; password policy enforced; login lockout after 5 failures.
- JWT access tokens carry a `ver` claim (token version) — a password reset/change
  instantly invalidates every outstanding token; refresh tokens are stored hashed
  and **rotate on use** (reuse detection revokes the session).
- Every protected endpoint requires auth; every object access is ownership-scoped
  (cross-user reads/writes return 404).
- KYC tiered monthly limits on external disbursements (Tier 1 / Tier 2).
- Beneficiary account numbers are encrypted at rest (Fernet) and masked in responses.
- Pydantic validation on every input; 1 MiB request cap; security headers;
  per-IP rate limiting (auth endpoints stricter).
- Audit log records registration, logins, password events, KYC submissions,
  rule changes, manual executions, admin actions — with IP.
- Secrets come from environment only; `ENVIRONMENT=production` refuses the
  default `SECRET_KEY`. Sandbox conveniences (dev verification tokens, the
  simulate-payin endpoint) are disabled in production.

### Provider integrations (real sandboxes, graceful sandbox fallback)

| Concern | Provider | Mode |
|---------|----------|------|
| Payments / dedicated virtual accounts / transfers / webhooks | **Paystack** test mode | Live API when `PAYSTACK_SECRET_KEY` is set; otherwise a clearly-labelled built-in sandbox provider |
| KYC (NIN/BVN + liveness) | **Dojah** sandbox | Live API when `DOJAH_API_KEY`/`DOJAH_APP_ID` are set; otherwise a clearly-labelled sandbox KYC provider |
| Email | SMTP (any free provider) | In-app notifications always; email when SMTP is configured |

Every response and notification states which provider served it, so nothing is
silently mocked. Add your own keys in `.env` to exercise the real provider flows.

---

## Deployment (free host — Render)

1. Push this repo to GitHub.
2. On [render.com](https://render.com) create a **Free Web Service** from the repo:
   - Runtime: Python 3 · Build: `pip install -e .` · Start:
     `uvicorn app.main:app --host 0.0.0.0 --port $PORT`
3. Environment: `ENVIRONMENT=production`, a random 32+ char `SECRET_KEY`,
   a free [Neon](https://neon.tech) Postgres URL as `DATABASE_URL`, plus your
   Paystack/Dojah sandbox keys.
4. Deploy. `/health` should return `{"status": "ok"}`.

---

## Testing

`python -m pytest -q` — **45 tests** across:

- `test_split_calculator.py` — percentage base, rounding, priority/tie-break, rule filtering.
- `test_auth.py` — registration, lockout, refresh rotation + reuse detection,
  email verification, password reset (sessions revoked), change password, validation.
- `test_wallets_beneficiaries.py` — CRUD, ownership scoping, PII masking, rule
  validation (fixed XOR percentage, exactly one destination, one rule per
  destination), KYC gating of financial actions.
- `test_splits.py` — **the money**: full-flow reconciliation, percentage-on-
  original-base, skip-never-partial, rounding remainder, idempotent Run Now,
  duplicate pay-in protection, wallet→salary transfers, paused rules, receipts/
  statements, notifications, multi-cycle splits, and ledger balance after every
  scenario.

## API exercise

- Postman collection: [`postman/PaySplit.postman_collection.json`](postman/PaySplit.postman_collection.json)
- curl walkthrough: [`API_EXAMPLES.md`](API_EXAMPLES.md)
- Tool-choice writeup: [`TOOL_CHOICES.md`](TOOL_CHOICES.md)
- Demo transcript: [`demo_output.txt`](demo_output.txt)
