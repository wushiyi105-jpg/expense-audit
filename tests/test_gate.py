"""Gate-by-gate determinism tests."""
from __future__ import annotations

import copy

from expense_audit.domain import gate as gate_mod
from expense_audit.domain import render, spec


def _gates(case, facts, output, report: str | None = None) -> list[dict]:
    probe = render.render_report(case, facts, output, [])
    return gate_mod.run_gates(case, facts, output, report if report is not None else probe)


def _failed(case, facts, output, report: str | None = None) -> list[str]:
    return [gate["check_id"] for gate in _gates(case, facts, output, report) if not gate["passed"]]


def test_all_gates_pass(case, facts, output, gates) -> None:
    assert len(gates) == 24
    assert len(gates) == len(spec.CHECK_LABELS)
    assert [gate["check_id"] for gate in gates] == [item[0] for item in spec.CHECK_LABELS]
    assert all(gate["passed"] for gate in gates)


def test_gate_summary(case, facts, output, gates) -> None:
    summary = gate_mod.gate_summary(gates)
    assert summary == {"passed": 24, "total": 24, "failed": []}


def test_g1_receipt_count(case, facts, output) -> None:
    broken = copy.deepcopy(output)
    broken["source_facts"]["receipt_count"] = 5
    assert "G1-1" in _failed(case, facts, broken)


def test_g1_needs_info_count(case, facts, output) -> None:
    broken = copy.deepcopy(output)
    broken["findings"][3]["verdict"] = "pass"
    assert "G1-2" in _failed(case, facts, broken)


def test_g1_eligible_amount(case, facts, output) -> None:
    broken = copy.deepcopy(output)
    broken["source_facts"]["eligible_total"] = 149900
    assert "G1-3" in _failed(case, facts, broken)


def test_g1_gap_count(case, facts, output) -> None:
    broken = copy.deepcopy(output)
    broken["source_facts"]["gap_total"] = 7
    assert "G1-4" in _failed(case, facts, broken)


def test_g1_claim_total(case, facts, output) -> None:
    broken = copy.deepcopy(output)
    broken["source_facts"]["claim_total"] = 0
    assert "G1-5" in _failed(case, facts, broken)


def test_g2_coverage(case, facts, output) -> None:
    broken = copy.deepcopy(output)
    broken["findings"].pop()
    failed = _failed(case, facts, broken)
    assert "G2-1" in failed and "G2-2" in failed


def test_g2_order(case, facts, output) -> None:
    broken = copy.deepcopy(output)
    broken["findings"][0], broken["findings"][1] = broken["findings"][1], broken["findings"][0]
    assert "G2-2" in _failed(case, facts, broken)


def test_g2_verdict_value(case, facts, output) -> None:
    broken = copy.deepcopy(output)
    broken["findings"][0]["verdict"] = "approved"
    assert "G2-3" in _failed(case, facts, broken)


def test_g2_verdict_matches_program(case, facts, output) -> None:
    broken = copy.deepcopy(output)
    broken["findings"][0]["verdict"] = "needs_info"
    assert "G2-4" in _failed(case, facts, broken)


def test_g3_attribution_length(case, facts, output) -> None:
    broken = copy.deepcopy(output)
    broken["findings"][0]["attribution"] = "收据不合规。"
    assert "G3-1" in _failed(case, facts, broken)


def test_g3_missing_label(case, facts, output) -> None:
    broken = copy.deepcopy(output)
    broken["findings"][1]["attribution"] = (
        "办公类单据经程序核验结论为不可报销，须按规则说明成因并完成补正，"
        "并核对费用明细与经办人签字。"
    )
    assert "G3-2" in _failed(case, facts, broken)


def test_g3_banned_terms(case, facts, output) -> None:
    broken = copy.deepcopy(output)
    broken["findings"][0]["attribution"] += "，保证能报，无需发票。"
    failed = _failed(case, facts, broken)
    assert "G3-3" in failed


def test_g3_stray_number(case, facts, output) -> None:
    broken = copy.deepcopy(output)
    broken["findings"][0]["attribution"] += "，按 777.77 元核减。"
    assert "G3-4" in _failed(case, facts, broken)


def test_g4_note_length(case, facts, output) -> None:
    broken = copy.deepcopy(output)
    broken["findings"][0]["supplement_note"] = "补交。"
    assert "G4-1" in _failed(case, facts, broken)


def test_g4_missing_doc(case, facts, output) -> None:
    broken = copy.deepcopy(output)
    broken["findings"][1]["supplement_note"] = "补交明细清单并确认金额，重新提交付款审批。"
    assert "G4-2" in _failed(case, facts, broken)


def test_g4_missing_action_word(case, facts, output) -> None:
    broken = copy.deepcopy(output)
    broken["findings"][0]["supplement_note"] = "合规发票缺失，材料不完整需要处理。"
    assert "G4-3" in _failed(case, facts, broken)


def test_g4_budget_note_required(case, facts, output) -> None:
    broken = copy.deepcopy(output)
    for finding in broken["findings"]:
        finding["supplement_note"] = finding["supplement_note"].replace("预算调整审批单", "")
    assert "G4-4" in _failed(case, facts, broken)


def test_g5_summary_length(case, facts, output) -> None:
    broken = copy.deepcopy(output)
    broken["summary"] = "本批已核验。"
    assert "G5-1" in _failed(case, facts, broken)


def test_g5_missing_anchor(case, facts, output) -> None:
    broken = copy.deepcopy(output)
    broken["summary"] = broken["summary"].replace("可报金额 1500.00", "可报金额按规则核减")
    assert "G5-2" in _failed(case, facts, broken)


def test_g5_banned_summary(case, facts, output) -> None:
    broken = copy.deepcopy(output)
    broken["summary"] += "本批保证能报。"
    assert "G5-3" in _failed(case, facts, broken)


def test_g6_section_order(case, facts, output) -> None:
    broken = copy.deepcopy(output)
    report = "七、风险提示\n六、金额汇总\n"
    assert "G6-1" in _failed(case, facts, broken, report)


def test_g6_row_counts(case, facts, output) -> None:
    broken = copy.deepcopy(output)
    probe = render.render_report(case, facts, broken, [])
    truncated = "\n".join(line for line in probe.splitlines() if not line.startswith("| G-"))
    assert "G6-2" in _failed(case, facts, broken, truncated)


def test_g7_risk_count(case, facts, output) -> None:
    broken = copy.deepcopy(output)
    broken["risks"] = broken["risks"][:1]
    assert "G7-1" in _failed(case, facts, broken)


def test_g7_blocked_hint(case, facts, output) -> None:
    broken = copy.deepcopy(output)
    for risk in broken["risks"]:
        risk["text"] = "预算余额不足，需重新测算后再安排付款。"
    assert "G7-2" in _failed(case, facts, broken)


def test_gate_failure_carries_failed_list(case, facts, output) -> None:
    broken = copy.deepcopy(output)
    broken["source_facts"]["receipt_count"] = 0
    failure = gate_mod.GateFailure(_gates(case, facts, broken))
    assert "G1-1" in [gate["check_id"] for gate in failure.failed]
    assert "gates failed" in str(failure)
