"""Split calculation.

Rules:
- Percentage rules are calculated from the ORIGINAL salary amount (the
  split base), never from a reduced running balance (FR-15).
- Rounding is ROUND_HALF_UP to the nearest kobo, applied consistently.
- The engine (not the calculator) enforces fund availability in priority
  order: a rule whose full requested amount is unavailable is skipped,
  never partially fulfilled (FR-19).
"""

from decimal import ROUND_HALF_UP, Decimal


def requested_amount(rule, base_kobo: int) -> int:
    if rule.rule_type == "percentage":
        return int(
            (Decimal(base_kobo) * Decimal(rule.percentage) / Decimal("100")).quantize(
                Decimal("1"), rounding=ROUND_HALF_UP
            )
        )
    if rule.rule_type == "fixed":
        return int(rule.amount_kobo)
    raise ValueError(f"Invalid split rule type: {rule.rule_type}")


def order_rules(rules: list) -> list:
    """Ascending priority; earlier-created rules win ties (FR-15)."""
    return sorted(rules, key=lambda r: (r.priority, r.created_at, r.id))


def calculate_splits(salary_kobo: int, rules: list) -> dict:
    """Preview helper: requested amounts for active rules against a base.

    Used by the /splits/calculate endpoint. Does not move money.
    """
    if salary_kobo <= 0:
        raise ValueError("Salary must be greater than zero")

    active = order_rules([r for r in rules if r.is_active and r.status == "active"])
    results = []
    total_requested = 0
    for rule in active:
        amount = requested_amount(rule, salary_kobo)
        if amount <= 0:
            raise ValueError("Split amount must be greater than zero")
        total_requested += amount
        results.append(
            {
                "rule_id": rule.id,
                "name": rule.name,
                "amount_kobo": amount,
                "beneficiary_id": rule.beneficiary_id,
                "wallet_id": rule.wallet_id,
                "priority": rule.priority,
            }
        )

    return {
        "salary_kobo": salary_kobo,
        "total_requested_kobo": total_requested,
        "remaining_if_all_funded_kobo": salary_kobo - total_requested,
        "exceeds_salary": total_requested > salary_kobo,
        "splits": results,
    }
