# API Examples (curl)

All amounts are **integer kobo** (₦1.00 = 100 kobo). Base URL below is
`http://localhost:8000`. Every authenticated call needs
`Authorization: Bearer <access_token>`.

## 1. Register and verify email

```bash
curl -s -X POST http://localhost:8000/auth/register \
  -H 'Content-Type: application/json' \
  -d '{
    "first_name": "Adaeze", "last_name": "Okafor",
    "email": "adaeze@example.com",
    "password": "Str0ngP@ss!", "confirm_password": "Str0ngP@ss!"
  }'
# -> { "user_id": 1, "email": "adaeze@example.com", "dev_verification_token": "..." }  (sandbox)

curl -s -X POST http://localhost:8000/auth/verify-email \
  -H 'Content-Type: application/json' -d '{"token": "<dev_verification_token>"}'
```

## 2. Sign in

```bash
curl -s -X POST http://localhost:8000/auth/login \
  -H 'Content-Type: application/json' \
  -d '{"email": "adaeze@example.com", "password": "Str0ngP@ss!"}'
# -> { "access_token": "...", "refresh_token": "...", "expires_in_minutes": 15 }
```

## 3. Profile + KYC (unlocks financial actions and the salary account)

```bash
curl -s -X PATCH http://localhost:8000/auth/me \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"country_code": "NG", "phone_number": "+2348012345678", "expected_salary_day": 28}'

curl -s -X POST http://localhost:8000/kyc/verify \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"identifier_type": "nin", "identifier": "12345678901"}'
# -> { "kyc_status": "approved", ... }  — dedicated salary account now provisioned

curl -s http://localhost:8000/auth/me -H "Authorization: Bearer $TOKEN"
# "salary_account_number": "111...", "salary_bank_name": "...", "salary_balance_kobo": 0
```

## 4. Wallets, beneficiary, split rules

```bash
curl -s -X POST http://localhost:8000/wallets/ \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"name": "Savings", "category": "Savings", "target_amount_kobo": 1200000000}'

curl -s -X POST http://localhost:8000/beneficiaries/ \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"name": "Mum", "category": "Family", "bank_name": "GTBank",
       "bank_code": "058", "account_number": "0123456789"}'

# 20% of every salary to Savings (percentage), ₦100,000 to Mum (fixed)
curl -s -X POST http://localhost:8000/split-rules/ \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"name": "Save 20%", "rule_type": "percentage", "percentage": 20,
       "wallet_id": 1, "priority": 1, "status": "active"}'

curl -s -X POST http://localhost:8000/split-rules/ \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"name": "Mum allowance", "rule_type": "fixed", "amount_kobo": 10000000,
       "beneficiary_id": 1, "priority": 2, "status": "active"}'
```

## 5. Salary pay-in → automatic split (sandbox; webhook path in production)

```bash
curl -s -X POST http://localhost:8000/splits/simulate-payin \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"salary_kobo": 60000000}'
# -> { "execution_id": 1, "execution_status": "successful" }

curl -s http://localhost:8000/splits/executions/1 -H "Authorization: Bearer $TOKEN"
# salary_amount_kobo 60000000, total_wallet 12000000, total_beneficiary 10000000,
# remaining 38000000  (allocated + remaining == salary, to the kobo)
```

In production the same path is driven by `POST /webhooks/paystack`
(`charge.success` on the dedicated virtual account), verified by HMAC-SHA512.

## 6. Manual Run Now — safe to retry

```bash
curl -s -X POST http://localhost:8000/splits/execute \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"idempotency_key": "run-now-001"}'
# Re-running with the same key returns the SAME execution — never pays twice.
```

## 7. History, balances, documents

```bash
curl -s "http://localhost:8000/transactions/?txn_status=successful" \
  -H "Authorization: Bearer $TOKEN"
curl -s  http://localhost:8000/transactions/1/receipt -H "Authorization: Bearer $TOKEN" -o receipt.txt
curl -s  http://localhost:8000/transactions/statement.csv -H "Authorization: Bearer $TOKEN" -o statement.csv
curl -s  http://localhost:8000/transactions/statement.pdf -H "Authorization: Bearer $TOKEN" -o statement.pdf
curl -s  http://localhost:8000/dashboard -H "Authorization: Bearer $TOKEN"
curl -s  http://localhost:8000/notifications/ -H "Authorization: Bearer $TOKEN"
```

## 8. Wallet funds back to the salary account

```bash
curl -s -X POST http://localhost:8000/wallets/1/transfer-to-salary \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"amount_kobo": 5000000, "idempotency_key": "move-back-001"}'
```
