"""Deterministic fact tests for the expense audit sample."""
from __future__ import annotations

import copy

import pytest

from expense_audit.domain import facts as facts_mod
from expense_audit.domain import spec


def _case(sample_case) -> dict:
    return copy.deepcopy(sample_case)


def test_counts_and_totals_match_sample(case, facts) -> None:
    assert facts["counts"]["receipt_count"] == 6
    assert facts["counts"]["needs_info_count"] == 1
    assert facts["counts"]["blocked_count"] == 4
    assert facts["totals"] == {
        "claim": "15420.00",
        "eligible": "1500.00",
        "pending": "6800.00",
        "blocked": "7120.00",
    }
    assert facts["budget"]["remaining"] == "5000.00"
    assert facts["budget"]["short"] is True


def test_receipt_order_is_blocked_then_needs_info_then_pass(case, facts) -> None:
    assert [item["receipt_id"] for item in facts["items"]] == [
        "R-01",
        "R-03",
        "R-04",
        "R-05",
        "R-06",
        "R-02",
    ]
    assert [item["seq"] for item in facts["items"]] == [1, 2, 3, 4, 5, 6]
    assert facts["items"][-1]["verdict"] == "pass"


def test_findings_per_receipt(case, facts) -> None:
    by_id = {item["receipt_id"]: item for item in facts["items"]}
    assert by_id["R-03"]["findings"] == ["not_reimbursable"]
    assert by_id["R-04"]["findings"] == ["expired", "wrong_title", "sum_mismatch"]
    assert by_id["R-05"]["findings"] == ["duplicate_invoice"]
    assert by_id["R-01"]["findings"] == ["duplicate_invoice", "over_standard"]
    assert by_id["R-06"]["findings"] == ["over_single_limit"]
    assert by_id["R-02"]["findings"] == []
    assert by_id["R-02"]["verdict"] == "pass"


def test_required_docs_follow_rule_table(case, facts) -> None:
    by_id = {item["receipt_id"]: item for item in facts["items"]}
    assert by_id["R-03"]["required_docs"] == ["合规发票"]
    assert by_id["R-04"]["required_docs"] == ["逾期情况说明", "正确抬头发票", "明细清单"]
    assert by_id["R-02"]["required_docs"] == []


def test_gap_ids_and_budget_gap(case, facts) -> None:
    gaps = facts["gaps"]
    assert [gap["gap_id"] for gap in gaps] == [f"G-{index:02d}" for index in range(1, 10)]
    assert gaps[-1]["doc"] == "预算调整审批单"
    assert gaps[-1]["receipt_id"] == "预算"
    assert sum(1 for gap in gaps[:-1] if gap["doc"] == "预算调整审批单") == 0


def test_anchors_and_deadline(case, facts) -> None:
    assert facts["anchors"] == [
        "单据 6 张",
        "待补件 1 张",
        "不可报 4 张",
        "可报金额 1500.00",
        "缺口 9 项",
    ]
    assert facts["resubmit_deadline"] == "2026-12-21"


def test_title_suffix_still_mismatches(sample_case) -> None:
    case = _case(sample_case)
    receipt = next(item for item in case["facts"]["receipts"] if item["receipt_id"] == "R-04")
    receipt["title"] = "云岚数字科技有限公司(成都)"
    duplicated = facts_mod._duplicate_numbers(case["facts"]["receipts"])
    item = facts_mod.evaluate_receipt(case, receipt, duplicated)
    assert "wrong_title" in item["findings"]


def test_within_deadline_and_standard_pass(case) -> None:
    receipt = {
        "receipt_id": "R-99",
        "type": "invoice_normal",
        "number": "FP-99",
        "title": "云岚数字科技有限公司",
        "date": "2026-12-01",
        "amount": "400.00",
        "category": "travel",
        "nights": 1,
    }
    item = facts_mod.evaluate_receipt(case, receipt, set())
    assert item["verdict"] == "pass"
    assert item["required_docs"] == []


def test_numbers_and_money_helpers() -> None:
    assert facts_mod.to_cents("1200.50", "amount") == 120050
    assert facts_mod.yuan(120050) == "1200.50"
    assert facts_mod.numbers_in("金额 500.00，共 3 张") == {"500.00", "3"}
    with pytest.raises(facts_mod.CaseValidationError):
        facts_mod.to_cents("abc", "amount")
    with pytest.raises(facts_mod.CaseValidationError):
        facts_mod.to_cents("0", "amount")


def test_duplicate_numbers_detects_same_invoice(case) -> None:
    assert facts_mod._duplicate_numbers(case["facts"]["receipts"]) == {"FP-2026-1001"}


def test_schema_constants_are_consistent() -> None:
    assert len(spec.CHECK_LABELS) == 24
    assert len(spec.REPORT_SECTIONS) == 8
    assert len(spec.RULES) == 9
    assert set(spec.FINDING_CODES) == set(spec.CODE_RULE)


@pytest.mark.parametrize(
    ("mutation", "needle"),
    [
        (lambda c: c["facts"]["receipts"][0].pop("receipt_id"), "receipt_id"),
        (lambda c: c["facts"]["receipts"][0].update({"type": "unknown"}), "type"),
        (lambda c: c["facts"]["receipts"][0].update({"category": "unknown"}), "category"),
        (lambda c: c["facts"]["receipts"][1].update({"receipt_id": "R-01"}), "duplicate"),
        (lambda c: c["facts"]["receipts"][0].update({"nights": 0}), "nights"),
    ],
)
def test_validation_errors(sample_case, mutation, needle) -> None:
    case = _case(sample_case)
    mutation(case)
    with pytest.raises(facts_mod.CaseValidationError) as error:
        facts_mod.validate_case(case)
    assert needle in str(error.value)
