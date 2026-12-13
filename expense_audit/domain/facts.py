"""Input validation and program-first expense verification."""
from __future__ import annotations

import hashlib
import json
import re
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from . import spec

REQUIRED_FIELDS = ("case_id", "title", "context", "as_of", "facts", "sources")
RECEIPT_FIELDS = ("receipt_id", "type", "date", "amount", "category")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
NUMBER_RE = re.compile(r"\d+(?:\.\d+)?")


class CaseValidationError(ValueError):
    """Raised when an input case misses required facts or sources."""


def load_case(path: Path) -> dict[str, Any]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise CaseValidationError("case root must be a JSON object")
    return data


def _text(value: Any, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise CaseValidationError(f"{field} must be a non-empty string")
    return value.strip()


def _date(value: Any, field: str) -> date:
    text = _text(value, field)
    if not DATE_RE.match(text):
        raise CaseValidationError(f"{field} must be YYYY-MM-DD")
    try:
        return date.fromisoformat(text)
    except ValueError as error:
        raise CaseValidationError(f"{field} is not a valid date: {text}") from error


def to_cents(value: Any, field: str) -> int:
    try:
        amount = Decimal(str(value))
    except (InvalidOperation, ValueError) as error:
        raise CaseValidationError(f"{field} must be a number") from error
    if amount <= 0:
        raise CaseValidationError(f"{field} must be positive")
    return int((amount * 100).quantize(Decimal("1")))


def yuan(cents: int) -> str:
    return f"{Decimal(cents) / 100:.2f}"


def numbers_in(text: str) -> set[str]:
    return set(NUMBER_RE.findall(text or ""))


def validate_case(case: dict[str, Any]) -> None:
    for field in REQUIRED_FIELDS:
        if field not in case:
            raise CaseValidationError(f"missing field: {field}")
    for field in ("case_id", "title", "context"):
        _text(case[field], field)
    _date(case["as_of"], "as_of")

    facts = case["facts"]
    if not isinstance(facts, dict):
        raise CaseValidationError("facts must be an object")
    company = facts.get("company")
    if not isinstance(company, dict):
        raise CaseValidationError("facts.company must be an object")
    _text(company.get("name"), "facts.company.name")
    _text(company.get("tax_id"), "facts.company.tax_id")
    employee = facts.get("employee")
    if not isinstance(employee, dict):
        raise CaseValidationError("facts.employee must be an object")
    for field in ("name", "department"):
        _text(employee.get(field), f"facts.employee.{field}")
    budget = facts.get("budget")
    if not isinstance(budget, dict):
        raise CaseValidationError("facts.budget must be an object")
    _text(budget.get("subject"), "facts.budget.subject")
    limit = to_cents(budget.get("limit"), "facts.budget.limit")
    used = int(to_cents(budget.get("used"), "facts.budget.used")) if budget.get("used") else 0
    if used > limit:
        raise CaseValidationError("facts.budget.used must not exceed limit")

    policy = facts.get("policy", {})
    if not isinstance(policy, dict):
        raise CaseValidationError("facts.policy must be an object")
    for key, default in (("hotel_limit", spec.HOTEL_LIMIT), ("meal_limit", spec.MEAL_LIMIT)):
        to_cents(policy.get(key, default), f"facts.policy.{key}")

    receipts = facts.get("receipts")
    if not isinstance(receipts, list) or not receipts:
        raise CaseValidationError("facts.receipts must be a non-empty array")
    seen: set[str] = set()
    for index, receipt in enumerate(receipts):
        if not isinstance(receipt, dict):
            raise CaseValidationError(f"receipts[{index}] must be an object")
        for field in RECEIPT_FIELDS:
            if field not in receipt:
                raise CaseValidationError(f"receipts[{index}].{field} is required")
        receipt_id = _text(receipt["receipt_id"], f"receipts[{index}].receipt_id")
        if receipt_id in seen:
            raise CaseValidationError(f"duplicate receipt_id: {receipt_id}")
        seen.add(receipt_id)
        if receipt["type"] not in spec.TYPES:
            raise CaseValidationError(f"receipts[{index}].type is not supported")
        if receipt["category"] not in spec.CATEGORIES:
            raise CaseValidationError(f"receipts[{index}].category is not supported")
        _date(receipt["date"], f"receipts[{index}].date")
        to_cents(receipt["amount"], f"receipts[{index}].amount")
        if "detail_sum" in receipt:
            to_cents(receipt["detail_sum"], f"receipts[{index}].detail_sum")
        for key in ("nights", "days"):
            if key in receipt and (not isinstance(receipt[key], int) or receipt[key] < 1):
                raise CaseValidationError(f"receipts[{index}].{key} must be positive int")

    sources = case["sources"]
    if not isinstance(sources, list) or not sources:
        raise CaseValidationError("sources must be a non-empty array")
    if len(sources) > spec.MAX_SOURCES:
        raise CaseValidationError(f"sources must not exceed {spec.MAX_SOURCES}")
    for index, source in enumerate(sources):
        if not isinstance(source, dict):
            raise CaseValidationError(f"sources[{index}] must be an object")
        _text(source.get("name"), f"sources[{index}].name")
        _text(source.get("version"), f"sources[{index}].version")


def canonical_digest(case: dict[str, Any]) -> str:
    payload = json.dumps(case, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _normalize_name(name: str) -> str:
    for token in ("（", "）", "(", ")", " "):
        name = name.replace(token, "")
    return name


def _duplicate_numbers(receipts: list[dict]) -> set[str]:
    counts: dict[str, int] = {}
    for receipt in receipts:
        number = (receipt.get("number") or "").strip()
        if number:
            counts[number] = counts.get(number, 0) + 1
    return {number for number, count in counts.items() if count > 1}


def evaluate_receipt(case: dict, receipt: dict, duplicated: set[str]) -> dict:
    facts = case["facts"]
    company = facts["company"]
    policy = facts.get("policy", {})
    as_of = date.fromisoformat(case["as_of"])
    received = date.fromisoformat(receipt["date"])
    amount = to_cents(receipt["amount"], "amount")
    detail = to_cents(receipt.get("detail_sum", receipt["amount"]), "detail_sum")
    hotel = to_cents(policy.get("hotel_limit", spec.HOTEL_LIMIT), "hotel")
    meal = to_cents(policy.get("meal_limit", spec.MEAL_LIMIT), "meal")
    single = to_cents(policy.get("single_limit", spec.SINGLE_LIMIT), "single")
    submit_days = int(policy.get("submit_days", spec.SUBMIT_DAYS))

    findings: list[str] = []
    if receipt["type"] in ("receipt", "none"):
        findings.append("not_reimbursable")
    if receipt["type"].startswith("invoice"):
        if _normalize_name(receipt.get("title", "")) != _normalize_name(company["name"]):
            findings.append("wrong_title")
    if (as_of - received).days > submit_days:
        findings.append("expired")
    number = (receipt.get("number") or "").strip()
    if number and number in duplicated:
        findings.append("duplicate_invoice")
    if receipt["category"] == "travel" and receipt.get("nights"):
        if amount > hotel * int(receipt["nights"]):
            findings.append("over_standard")
    if receipt["category"] == "meal" and receipt.get("days"):
        if amount > meal * int(receipt["days"]):
            findings.append("over_standard")
    if amount > single:
        findings.append("over_single_limit")
    if detail != amount:
        findings.append("sum_mismatch")

    ordered = [code for code in spec.CODE_ORDER if code in findings]
    docs: list[str] = []
    for code in ordered:
        for doc in spec.FINDING_CODES[code]["docs"]:
            if doc not in docs:
                docs.append(doc)
    if any(spec.FINDING_CODES[code]["severity"] == "block" for code in ordered):
        verdict = "blocked"
    elif ordered:
        verdict = "needs_info"
    else:
        verdict = "pass"

    return {
        "receipt_id": receipt["receipt_id"],
        "type": receipt["type"],
        "type_label": spec.TYPE_LABELS[receipt["type"]],
        "category": receipt["category"],
        "category_label": spec.CATEGORY_LABELS[receipt["category"]],
        "date": receipt["date"],
        "number": number,
        "title": (receipt.get("title") or "").strip(),
        "amount": amount,
        "amount_text": yuan(amount),
        "findings": ordered,
        "labels": [spec.FINDING_CODES[code]["label"] for code in ordered],
        "required_docs": docs,
        "verdict": verdict,
        "verdict_label": spec.STATUS_LABELS[verdict],
    }


def compute_facts(case: dict, items: list[dict] | None = None) -> dict:
    receipts = case["facts"]["receipts"]
    duplicated = _duplicate_numbers(receipts)
    if items is None:
        items = [evaluate_receipt(case, receipt, duplicated) for receipt in receipts]
    ordered = spec.sort_receipts(items)
    for index, item in enumerate(ordered, start=1):
        item["seq"] = index

    budget = case["facts"]["budget"]
    limit = to_cents(budget["limit"], "limit")
    used = to_cents(budget.get("used", 0), "used") if budget.get("used") else 0
    remaining = limit - used

    claim_total = sum(item["amount"] for item in ordered)
    blocked_total = sum(item["amount"] for item in ordered if item["verdict"] == "blocked")
    pending_total = sum(item["amount"] for item in ordered if item["verdict"] == "needs_info")
    eligible_total = sum(item["amount"] for item in ordered if item["verdict"] == "pass")

    gaps: list[dict] = []
    for item in ordered:
        for doc in item["required_docs"]:
            gaps.append(
                {
                    "gap_id": f"G-{len(gaps) + 1:02d}",
                    "receipt_id": item["receipt_id"],
                    "doc": doc,
                }
            )
    budget_short = eligible_total + pending_total > remaining
    if budget_short:
        gaps.append(
            {
                "gap_id": f"G-{len(gaps) + 1:02d}",
                "receipt_id": "预算",
                "doc": spec.FINDING_CODES["budget_exceeded"]["docs"][0],
            }
        )

    counts = {
        "receipt_count": len(ordered),
        "needs_info_count": sum(1 for item in ordered if item["verdict"] == "needs_info"),
        "blocked_count": sum(1 for item in ordered if item["verdict"] == "blocked"),
        "gap_total": len(gaps),
    }
    anchors = [
        f"单据 {counts['receipt_count']} 张",
        f"待补件 {counts['needs_info_count']} 张",
        f"不可报 {counts['blocked_count']} 张",
        f"可报金额 {yuan(eligible_total)}",
        f"缺口 {counts['gap_total']} 项",
    ]
    resubmit = date.fromisoformat(case["as_of"]) + timedelta(
        days=int(case["facts"].get("policy", {}).get("resubmit_days", spec.RESUBMIT_DAYS))
    )

    numbers: set[str] = {str(value) for value in counts.values()}
    numbers.update(
        {
            yuan(claim_total),
            yuan(blocked_total),
            yuan(pending_total),
            yuan(eligible_total),
            yuan(remaining),
            str(spec.SUBMIT_DAYS),
            str(int(case["facts"].get("policy", {}).get("resubmit_days", spec.RESUBMIT_DAYS))),
            spec.HOTEL_LIMIT,
            spec.MEAL_LIMIT,
            spec.SINGLE_LIMIT,
        }
    )
    numbers.update(case["as_of"].split("-"))
    numbers.update(resubmit.isoformat().split("-"))
    for item in ordered:
        numbers.update(item["date"].split("-"))
        numbers.add(item["amount_text"])
        for index in range(1, 10):
            numbers.add(str(index))

    sources = [
        {"name": item["name"].strip(), "version": item["version"].strip()}
        for item in case["sources"]
    ]
    return {
        "counts": counts,
        "items": ordered,
        "gaps": gaps,
        "budget": {
            "subject": budget["subject"],
            "limit": yuan(limit),
            "used": yuan(used),
            "remaining": yuan(remaining),
            "short": budget_short,
        },
        "totals": {
            "claim": yuan(claim_total),
            "eligible": yuan(eligible_total),
            "pending": yuan(pending_total),
            "blocked": yuan(blocked_total),
        },
        "anchors": anchors,
        "numbers": sorted(numbers),
        "resubmit_deadline": resubmit.isoformat(),
        "sources": sources,
        "rule_version": spec.RULE_VERSION,
    }


def full_facts(case: dict[str, Any]) -> dict[str, Any]:
    """Program facts plus the case context needed by the seven read-only tools."""
    items = _evaluate_all(case)
    facts = compute_facts(case, items)
    return {
        **facts,
        "case": case,
        "case_id": case["case_id"].strip(),
        "title": case["title"].strip(),
        "as_of": case["as_of"],
        "employee": case["facts"]["employee"],
        "company": case["facts"]["company"],
        "policy": case["facts"].get("policy", {}),
    }


def _evaluate_all(case: dict[str, Any]) -> list[dict[str, Any]]:
    duplicated = _duplicate_numbers(case["facts"]["receipts"])
    return [
        evaluate_receipt(case, receipt, duplicated)
        for receipt in case["facts"]["receipts"]
    ]


def draft_text(case: dict, facts: dict) -> str:
    payload = {
        "case_id": case["case_id"],
        "counts": facts["counts"],
        "totals": facts["totals"],
        "items": [
            {
                "receipt_id": item["receipt_id"],
                "verdict": item["verdict"],
                "findings": item["findings"],
                "required_docs": item["required_docs"],
            }
            for item in facts["items"]
        ],
    }
    return json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def trace_text(facts: dict) -> str:
    return " | ".join(facts["anchors"])
