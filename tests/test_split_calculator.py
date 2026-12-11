from datetime import datetime, timezone
from decimal import Decimal

from app.services.split_calculator import calculate_splits, requested_amount


class FakeRule:
    def __init__(self, id, rule_type, amount_kobo=None, percentage=None,
                 priority=1, is_active=True, status="active"):
        self.id = id
        self.rule_type = rule_type
        self.amount_kobo = amount_kobo
        self.percentage = Decimal(percentage) if percentage is not None else None
        self.priority = priority
        self.is_active = is_active
        self.status = status
        self.beneficiary_id = None
        self.wallet_id = id
        self.created_at = datetime.now(timezone.utc)
        self.name = f"rule-{id}"


def test_percentage_uses_original_base_not_running_balance():
    rules = [
        FakeRule(1, "fixed", amount_kobo=100_000, priority=1),
        FakeRule(2, "percentage", percentage="10", priority=2),
    ]
    result = calculate_splits(600_000, rules)
    # 10% of the ORIGINAL 600,000 = 60,000, not 10% of what remains.
    assert result["splits"][1]["amount_kobo"] == 60_000


def test_rounding_half_up():
    rule = FakeRule(1, "percentage", percentage="33.33")
    # 100_001 * 33.33% = 33_330.3333 -> 33_330
    assert requested_amount(rule, 100_001) == 33_330
    rule2 = FakeRule(2, "percentage", percentage="0.01")
    # 50_000 * 0.01% = 5.0 -> 5
    assert requested_amount(rule2, 50_000) == 5


def test_priority_order_and_created_tiebreak():
    rules = [
        FakeRule(1, "fixed", amount_kobo=100, priority=5),
        FakeRule(2, "fixed", amount_kobo=200, priority=1),
        FakeRule(3, "fixed", amount_kobo=300, priority=1),
    ]
    result = calculate_splits(1_000, rules)
    assert [s["rule_id"] for s in result["splits"]] == [2, 3, 1]


def test_inactive_and_draft_rules_excluded():
    rules = [
        FakeRule(1, "fixed", amount_kobo=100, is_active=False),
        FakeRule(2, "fixed", amount_kobo=200, status="draft"),
        FakeRule(3, "fixed", amount_kobo=300),
    ]
    result = calculate_splits(1_000, rules)
    assert [s["rule_id"] for s in result["splits"]] == [3]


def test_exceeds_salary_flagged_not_raised():
    rules = [FakeRule(1, "fixed", amount_kobo=700_000)]
    result = calculate_splits(600_000, rules)
    assert result["exceeds_salary"] is True
    assert result["remaining_if_all_funded_kobo"] == -100_000


def test_zero_salary_rejected():
    try:
        calculate_splits(0, [])
        raise AssertionError("expected ValueError")
    except ValueError:
        pass
