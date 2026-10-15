"""Cost per research account on synthetic data (M6)."""
from __future__ import annotations

from datetime import date
from decimal import Decimal

from fa.alerts import cost
from fa.alerts.cost import RunRow, UsageRow

DAY = date(2026, 10, 15)
ALICE = "aaaaaaaa-0000-0000-0000-000000000001"
BOB = "bbbbbbbb-0000-0000-0000-000000000002"
PAYER_A = "operator-session:" + "a" * 64
PAYER_B = "byok:" + "b" * 64
PAYER_X = "operator-session:" + "c" * 64


def report(usage=(), links=(), runs=(), records=()):
    return cost.cost_report(list(usage), list(links), list(runs), list(records))


def row(result, owner):
    return next(r for r in result["rows"] if r["owner"] == owner)


def test_a_linked_payers_answers_belong_to_its_owner():
    result = report([UsageRow(PAYER_A, DAY, 3, 1200, Decimal("0.042"))], [(ALICE, PAYER_A, DAY)])
    assert row(result, ALICE)["answers"] == {"questions": 3, "tokens": 1200, "cost_usd": "0.042000"}


def test_unlinked_payers_form_one_no_account_group():
    result = report([UsageRow(PAYER_X, DAY, 2, 500, Decimal("0.01")), UsageRow(PAYER_B, DAY, 1, 100, Decimal("0.002"))])
    assert row(result, cost.NO_ACCOUNT)["answers"]["questions"] == 3


def test_a_link_on_another_day_does_not_attribute_usage():
    result = report([UsageRow(PAYER_A, DAY, 1, 10, Decimal("0.001"))], [(ALICE, PAYER_A, date(2026, 10, 14))])
    assert [r["owner"] for r in result["rows"]] == [cost.NO_ACCOUNT]


def test_a_payer_shared_by_two_owners_is_split_evenly():
    result = report([UsageRow(PAYER_A, DAY, 2, 100, Decimal("0.02"))], [(ALICE, PAYER_A, DAY), (BOB, PAYER_A, DAY)])
    assert (row(result, ALICE)["answers"]["cost_usd"], result["payer_days_shared_by_owners"]) == ("0.010000", 1)


def test_alert_work_is_shared_by_active_rules():
    result = report(runs=[RunRow(DAY, 40, 1000, {ALICE: 3, BOB: 1})])
    assert (row(result, ALICE)["alert_work"]["sec_requests"], row(result, BOB)["alert_work"]["sec_requests"]) == (30, 10)


def test_alert_work_with_no_active_rule_is_unattributed():
    result = report(runs=[RunRow(DAY, 3, 200, {})])
    assert row(result, cost.UNATTRIBUTED)["alert_work"]["sec_requests"] == 3


def test_stored_characters_are_reported_per_owner_and_day():
    result = report(records=[(ALICE, DAY, 1200), (ALICE, DAY, 300)])
    assert row(result, ALICE)["stored_chars_created"] == 1500


def test_totals_add_every_group():
    result = report([UsageRow(PAYER_A, DAY, 3, 1200, Decimal("0.04")), UsageRow(PAYER_X, DAY, 1, 10, Decimal("0.01"))],
                    [(ALICE, PAYER_A, DAY)], [RunRow(DAY, 4, 100, {ALICE: 1})], [(ALICE, DAY, 7)])
    assert result["totals"] == {"answers": {"questions": 4, "tokens": 1210, "cost_usd": "0.050000"},
                                "alert_work": {"runs_share": 1, "sec_requests": 4, "evaluation_ms": 100},
                                "stored_chars_created": 7}


class FakeWork:
    def __init__(self, inserted: bool):
        self.inserted = inserted
        self.committed = False
        self.params = None

    def execute(self, sql, params):
        self.params = params
        inserted = self.inserted

        class Result:
            def fetchone(self):
                return (params[0],) if inserted else None
        return Result()

    def commit(self):
        self.committed = True


def test_linking_reports_a_new_link():
    work = FakeWork(inserted=True)
    assert (cost.link_owner_payer(work, ALICE, PAYER_A, DAY), work.committed) == (True, True)


def test_linking_twice_on_one_day_is_not_new():
    assert cost.link_owner_payer(FakeWork(inserted=False), ALICE, PAYER_A, DAY) is False
