from decimal import Decimal, ROUND_HALF_UP


def calculate_splits(salary_kobo: int, rules: list):
    if salary_kobo <= 0:
        raise ValueError("Salary must be greater than zero")

    results = []
    total_split = 0

    for rule in rules:
        if not rule.is_active:
            continue

        if rule.rule_type == "percentage":
            amount = int(
                (
                    Decimal(salary_kobo)
                    * rule.percentage
                    / Decimal("100")
                ).quantize(
                    Decimal("1"),
                    rounding=ROUND_HALF_UP
                )
            )

        elif rule.rule_type == "fixed":
            amount = rule.amount_kobo

        else:
            raise ValueError("Invalid split rule type")

        if amount <= 0:
            raise ValueError("Split amount must be greater than zero")

        total_split += amount

        results.append({
            "rule_id": rule.id,
            "name": rule.name,
            "amount_kobo": amount,
            "beneficiary_id": rule.beneficiary_id,
            "wallet_id": rule.wallet_id
        })

    if total_split > salary_kobo:
        raise ValueError("Split rules exceed available salary")

    return {
        "salary_kobo": salary_kobo,
        "total_split_kobo": total_split,
        "remaining_kobo": salary_kobo - total_split,
        "splits": results
    }