"""Twenty-four deterministic gates over the model narrative."""
from __future__ import annotations

from typing import Any

from . import facts as facts_mod
from . import spec


class GateFailure(RuntimeError):
    """Raised when one or more gates reject the narrative."""

    def __init__(self, gates: list[dict]) -> None:
        self.gates = gates
        self.failed = [gate for gate in gates if not gate["passed"]]
        names = ", ".join(gate["check_id"] for gate in self.failed)
        super().__init__(f"gates failed: {names}")


def _gate(check_id: str, label: str, passed: bool, detail: str) -> dict:
    return {"check_id": check_id, "label": label, "passed": bool(passed), "detail": detail}


def _bad_terms(text: str) -> list[str]:
    lowered = text.lower()
    return [term for term in spec.BANNED_TERMS + spec.FABRICATION_TERMS if term in lowered]


def run_gates(case: dict, facts: dict, output: dict[str, Any], report: str) -> list[dict]:
    items = {item["receipt_id"]: item for item in facts["items"]}
    findings = output["findings"]
    counts = facts["counts"]
    source = output["source_facts"]
    gates: list[dict] = []

    # G1 事实回显
    expected = {
        "receipt_count": counts["receipt_count"],
        "needs_info_count": counts["needs_info_count"],
        "blocked_count": counts["blocked_count"],
        "eligible_total": int(round(float(facts["totals"]["eligible"]) * 100)),
        "gap_total": counts["gap_total"],
        "claim_total": int(round(float(facts["totals"]["claim"]) * 100)),
    }
    mismatch = [key for key in spec.SOURCE_FACT_KEYS if source[key] != expected[key]]
    gates.append(
        _gate(
            "G1-1",
            "单据计数与程序判定一致",
            source["receipt_count"] == counts["receipt_count"],
            f"expected={expected}",
        )
    )
    needs = sum(1 for item in findings if item["verdict"] == "needs_info")
    blocked = sum(1 for item in findings if item["verdict"] == "blocked")
    gates.append(
        _gate(
            "G1-2",
            "待补件与不可报计数一致",
            needs == counts["needs_info_count"] and blocked == counts["blocked_count"],
            f"needs={needs}/{counts['needs_info_count']} "
            f"blocked={blocked}/{counts['blocked_count']}",
        )
    )
    gates.append(
        _gate(
            "G1-3",
            "可报金额一致",
            source["eligible_total"] == expected["eligible_total"],
            f"eligible={source['eligible_total']}/{expected['eligible_total']}",
        )
    )
    gates.append(
        _gate(
            "G1-4",
            "补件缺口计数一致",
            source["gap_total"] == counts["gap_total"],
            f"gap={source['gap_total']}/{counts['gap_total']}",
        )
    )
    gates.append(
        _gate(
            "G1-5",
            "申报总额一致",
            source["claim_total"] == expected["claim_total"],
            f"claim={source['claim_total']}/{expected['claim_total']}",
        )
    )
    if mismatch:
        gates[0]["detail"] = f"mismatch={mismatch}"
    gates[0]["passed"] = not mismatch

    # G2 归因覆盖与结论
    ids = [item["receipt_id"] for item in findings]
    gates.append(
        _gate(
            "G2-1",
            "归因覆盖全部单据且无重复",
            sorted(ids) == sorted(items) and len(set(ids)) == len(ids),
            f"ids={ids}",
        )
    )
    gates.append(
        _gate(
            "G2-2",
            "归因顺序与程序排序一致",
            ids == [item["receipt_id"] for item in facts["items"]],
            f"ids={ids}",
        )
    )
    invalid = [item["receipt_id"] for item in findings if item["verdict"] not in spec.STATUSES]
    gates.append(_gate("G2-3", "结论取值合法", not invalid, f"invalid={invalid}"))
    wrong = [
        item["receipt_id"]
        for item in findings
        if items.get(item["receipt_id"], {}).get("verdict") != item["verdict"]
    ]
    gates.append(_gate("G2-4", "结论与程序判定一致", not wrong, f"wrong={wrong}"))

    # G3 归因说明
    short = [
        item["receipt_id"]
        for item in findings
        if not spec.REASON_MIN <= len(item["attribution"]) <= spec.REASON_MAX
    ]
    gates.append(_gate("G3-1", "归因长度合规", not short, f"bad={short}"))
    missing_labels: dict[str, list[str]] = {}
    for item in findings:
        labels = items[item["receipt_id"]]["labels"]
        absent = [label for label in labels if label not in item["attribution"]]
        if absent:
            missing_labels[item["receipt_id"]] = absent
    gates.append(
        _gate("G3-2", "归因列出全部异常标签", not missing_labels, f"missing={missing_labels}")
    )
    banned = {item["receipt_id"]: _bad_terms(item["attribution"]) for item in findings}
    banned = {key: value for key, value in banned.items() if value}
    gates.append(_gate("G3-3", "归因不含承诺性用语", not banned, f"hits={banned}"))
    allowed = set(facts["numbers"])
    stray = {
        item["receipt_id"]: sorted(facts_mod.numbers_in(item["attribution"]) - allowed)
        for item in findings
        if facts_mod.numbers_in(item["attribution"]) - allowed
    }
    gates.append(_gate("G3-4", "归因数字在事实白名单内", not stray, f"stray={stray}"))

    # G4 补件说明
    note_len = [
        item["receipt_id"]
        for item in findings
        if not spec.NOTE_MIN <= len(item["supplement_note"]) <= spec.NOTE_MAX
    ]
    gates.append(_gate("G4-1", "补件说明长度合规", not note_len, f"bad={note_len}"))
    missing_docs: dict[str, list[str]] = {}
    for item in findings:
        docs = items[item["receipt_id"]]["required_docs"]
        absent = [doc for doc in docs if doc not in item["supplement_note"]]
        if absent:
            missing_docs[item["receipt_id"]] = absent
    gates.append(
        _gate("G4-2", "补件说明含全部必需材料", not missing_docs, f"missing={missing_docs}")
    )
    no_action = [
        item["receipt_id"]
        for item in findings
        if items[item["receipt_id"]]["required_docs"]
        and not any(word in item["supplement_note"] for word in spec.ACTION_WORDS)
    ]
    gates.append(_gate("G4-3", "补件说明含动作词", not no_action, f"bad={no_action}"))
    if facts["budget"]["short"]:
        budget_doc = spec.FINDING_CODES["budget_exceeded"]["docs"][0]
        mentioned = any(budget_doc in item["supplement_note"] for item in findings)
        gates.append(
            _gate("G4-4", "待补件单据均有补件说明", mentioned, f"budget_doc={budget_doc}")
        )
    else:
        filled = [item["receipt_id"] for item in findings if item["supplement_note"].strip()]
        gates.append(_gate("G4-4", "待补件单据均有补件说明", bool(filled), f"filled={len(filled)}"))

    # G5 摘要
    summary = output["summary"]
    gates.append(
        _gate(
            "G5-1",
            "摘要长度合规",
            spec.SUMMARY_MIN <= len(summary) <= spec.SUMMARY_MAX,
            f"len={len(summary)}",
        )
    )
    missing_anchors = [anchor for anchor in facts["anchors"] if anchor not in summary]
    gates.append(
        _gate("G5-2", "摘要含五项锚点", not missing_anchors, f"missing={missing_anchors}")
    )
    narrative = " ".join(item["attribution"] + item["supplement_note"] for item in findings)
    all_text = summary + " " + narrative
    hits = _bad_terms(all_text)
    stray_summary = sorted(facts_mod.numbers_in(summary) - allowed)
    gates.append(
        _gate(
            "G5-3",
            "摘要无禁用词且数字合规",
            not hits and not stray_summary,
            f"hits={hits} stray={stray_summary}",
        )
    )

    # G6 结构
    positions = [report.find(section) for section in spec.REPORT_SECTIONS]
    ordered = all(position >= 0 for position in positions) and positions == sorted(positions)
    gates.append(_gate("G6-1", "报告八节齐全有序", ordered, f"positions={positions}"))
    receipt_rows = sum(1 for line in report.splitlines() if line.startswith("| P-"))
    gap_rows = sum(1 for line in report.splitlines() if line.startswith("| G-"))
    gates.append(
        _gate(
            "G6-2",
            "单据表与补件表行数匹配",
            receipt_rows == counts["receipt_count"] and gap_rows == counts["gap_total"],
            f"receipt_rows={receipt_rows} gap_rows={gap_rows}",
        )
    )

    # G7 风险
    risks = output["risks"]
    levels_ok = all(risk["level"] in ("高", "中", "低") for risk in risks)
    gates.append(
        _gate(
            "G7-1",
            "风险条数与等级合规",
            spec.RISK_MIN <= len(risks) <= spec.RISK_MAX and levels_ok,
            f"count={len(risks)} levels_ok={levels_ok}",
        )
    )
    if counts["blocked_count"]:
        hinted = any("不可报" in risk["text"] or "发票" in risk["text"] for risk in risks)
    else:
        hinted = True
    gates.append(
        _gate("G7-2", "存在不可报单据时必须提示", hinted, f"blocked={counts['blocked_count']}")
    )

    if len(gates) != len(spec.CHECK_LABELS):
        raise AssertionError(f"gate count {len(gates)} != {len(spec.CHECK_LABELS)}")
    return gates


def gate_summary(gates: list[dict]) -> dict:
    passed = sum(1 for gate in gates if gate["passed"])
    failed = [gate["check_id"] for gate in gates if not gate["passed"]]
    return {"passed": passed, "total": len(gates), "failed": failed}
