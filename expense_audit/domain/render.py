"""Markdown checklist and machine package rendering."""
from __future__ import annotations

from typing import Any

from . import spec


def _cell(text: Any) -> str:
    return str(text).replace("|", "/").replace("\n", " ")


def _counts_table(facts: dict) -> list[str]:
    counts = facts["counts"]
    rows = [
        ("单据总数", counts["receipt_count"]),
        ("通过", counts["receipt_count"] - counts["needs_info_count"] - counts["blocked_count"]),
        ("待补件", counts["needs_info_count"]),
        ("不可报销", counts["blocked_count"]),
        ("补件项", counts["gap_total"]),
    ]
    lines = ["| 指标 | 数值 |", "| --- | --- |"]
    lines.extend(f"| {name} | {value} |" for name, value in rows)
    return lines


def render_report(case: dict, facts: dict, output: dict, gates: list[dict]) -> str:
    employee = case["facts"]["employee"]
    budget = facts["budget"]
    totals = facts["totals"]
    lines: list[str] = [
        f"# 报销补件核对单 {case['case_id']}",
        "",
        f"- 标题：{case['title']}",
        f"- 基准日：{case['as_of']}",
        f"- 规则版本：{facts['rule_version']}",
        f"- 报销人：{employee['name']}（{employee['department']}）",
        "",
    ]

    lines += [f"## {spec.REPORT_SECTIONS[0]}", "", output["summary"], ""]
    lines += _counts_table(facts)
    lines.append("")
    lines.append("锚点：" + "；".join(facts["anchors"]))
    lines.append("")

    lines += [
        f"## {spec.REPORT_SECTIONS[1]}",
        "",
        f"- 公司：{case['facts']['company']['name']}",
        f"- 预算科目：{budget['subject']}；额度 {budget['limit']}，已用 {budget['used']}，"
        f"余额 {budget['remaining']}",
        f"- 补件截止：{facts['resubmit_deadline']}",
        "",
        "| 序号 | 单号 | 日期 | 类型 | 类别 | 金额 |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for item in facts["items"]:
        lines.append(
            f"| {item['seq']} | {_cell(item['receipt_id'])} | {item['date']} | "
            f"{item['type_label']} | {item['category_label']} | {item['amount_text']} |"
        )
    lines.append("")

    lines += [
        f"## {spec.REPORT_SECTIONS[2]}",
        "",
        "| 单据 | 单号 | 金额 | 结论 | 异常 | 补件 |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for item in facts["items"]:
        lines.append(
            f"| P-{item['seq']:02d} | {_cell(item['receipt_id'])} | {item['amount_text']} | "
            f"{item['verdict_label']} | {'、'.join(item['labels']) or '无'} | "
            f"{'、'.join(item['required_docs']) or '无'} |"
        )
    lines.append("")

    lines += [f"## {spec.REPORT_SECTIONS[3]}", ""]
    attributions = {item["receipt_id"]: item for item in output["findings"]}
    for item in facts["items"]:
        finding = attributions.get(item["receipt_id"], {})
        lines.append(f"### {item['receipt_id']} {item['category_label']} {item['amount_text']}")
        lines.append("")
        lines.append(f"- 结论：{item['verdict_label']}")
        lines.append(f"- 异常：{'、'.join(item['labels']) or '无'}")
        lines.append(f"- 归因：{finding.get('attribution', '（模型未提供归因）')}")
        lines.append("")

    lines += [
        f"## {spec.REPORT_SECTIONS[4]}",
        "",
        "| 序号 | 单据 | 材料 | 说明 |",
        "| --- | --- | --- | --- |",
    ]
    notes = {item["receipt_id"]: item["supplement_note"] for item in output["findings"]}
    for gap in facts["gaps"]:
        note = notes.get(gap["receipt_id"], "")
        if gap["receipt_id"] == "预算":
            note = next(
                (
                    item["supplement_note"]
                    for item in output["findings"]
                    if spec.FINDING_CODES["budget_exceeded"]["docs"][0] in item["supplement_note"]
                ),
                "",
            )
        lines.append(
            f"| {gap['gap_id']} | {_cell(gap['receipt_id'])} | {_cell(gap['doc'])} | "
            f"{_cell(note) or '—'} |"
        )
    if not facts["gaps"]:
        lines.append("| 无 | 无 | 无 | 无需补件 |")
    lines.append("")

    lines += [
        f"## {spec.REPORT_SECTIONS[5]}",
        "",
        "| 项目 | 金额 |",
        "| --- | --- |",
        f"| 申报总额 | {totals['claim']} |",
        f"| 可报金额 | {totals['eligible']} |",
        f"| 待补件金额 | {totals['pending']} |",
        f"| 不可报金额 | {totals['blocked']} |",
        f"| 预算余额 | {budget['remaining']} |",
        "",
    ]

    lines += [
        f"## {spec.REPORT_SECTIONS[6]}",
        "",
        "| 序号 | 等级 | 说明 |",
        "| --- | --- | --- |",
    ]
    for index, risk in enumerate(output["risks"], start=1):
        lines.append(f"| R-{index:02d} | {risk['level']} | {_cell(risk['text'])} |")
    lines.append("")

    lines += [f"## {spec.REPORT_SECTIONS[7]}", "", "| 规则 | 名称 | 口径 |", "| --- | --- | --- |"]
    for rule in spec.RULES:
        lines.append(f"| {rule['rule_id']} | {_cell(rule['name'])} | {_cell(rule['text'])} |")
    lines.append("")
    lines.append("| 门禁 | 校验项 | 结果 |")
    lines.append("| --- | --- | --- |")
    for gate in gates:
        lines.append(
            f"| {gate['check_id']} | {_cell(gate['label'])} | "
            f"{'通过' if gate['passed'] else '未通过'} |"
        )
    lines.append("")
    lines.append("来源：")
    for source in facts["sources"]:
        lines.append(f"- {source['name']}（{source['version']}）")
    lines.append("")
    return "\n".join(lines)


def render_package(case: dict, facts: dict, output: dict) -> str:
    counts = facts["counts"]
    totals = facts["totals"]
    lines = [
        f"package: {case['title']}",
        f"case_id: {case['case_id']}",
        f"rule_version: {facts['rule_version']}",
        f"as_of: {case['as_of']}",
        f"resubmit_deadline: {facts['resubmit_deadline']}",
        f"anchors: {' | '.join(facts['anchors'])}",
        "",
    ]
    findings = {item["receipt_id"]: item for item in output["findings"]}
    for item in facts["items"]:
        finding = findings.get(item["receipt_id"], {})
        lines.append(f"## P-{item['seq']:02d} {item['receipt_id']} {item['category_label']}")
        lines.append(f"verdict: {item['verdict']}")
        lines.append(f"amount: {item['amount_text']}")
        lines.append(f"findings: {', '.join(item['findings']) or 'none'}")
        lines.append(f"required_docs: {', '.join(item['required_docs']) or 'none'}")
        lines.append(f"attribution: {finding.get('attribution', 'n/a')}")
        lines.append(f"supplement: {finding.get('supplement_note', 'n/a')}")
        lines.append("")
    lines.append("gaps:")
    for gap in facts["gaps"]:
        lines.append(f"- {gap['gap_id']} {gap['receipt_id']} {gap['doc']}")
    lines.append("")
    lines.append("risks:")
    for risk in output["risks"]:
        lines.append(f"- [{risk['level']}] {risk['text']}")
    lines.append("")
    lines.append(
        "counts: "
        f"receipts={counts['receipt_count']} needs_info={counts['needs_info_count']} "
        f"blocked={counts['blocked_count']} gaps={counts['gap_total']}"
    )
    lines.append(
        f"totals: claim={totals['claim']} eligible={totals['eligible']} "
        f"pending={totals['pending']} blocked={totals['blocked']}"
    )
    lines.append(f"summary: {output['summary']}")
    lines.append("")
    return "\n".join(lines)
