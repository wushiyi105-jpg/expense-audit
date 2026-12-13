"""Seven read-only tools for the expense-audit stage C agent."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from datetime import date
from typing import Any

from . import spec

TOOL_STEP_LIMIT = 5
TOOL_VERSION = "stage-c-v1"


class ToolError(Exception):
    """Base class for evidence tool failures."""


class ToolNotFoundError(ToolError):
    pass


class ToolArgumentError(ToolError):
    pass


class ToolRegistry:
    """Read-only deterministic views over immutable program facts."""

    def __init__(self, facts: dict[str, Any]) -> None:
        self.facts = facts
        self._tools: dict[str, tuple[str, set[str], Callable[[dict[str, Any]], Any]]] = {
            "audit_overview": (
                "查看批次、单据与金额总量、四类结论计数、五项锚点、补件截止与来源。",
                set(),
                self._audit_overview,
            ),
            "receipt_detail": (
                "按单据 ID 查看类型、类别、日期、金额、程序结论、异常与必需补件。",
                {"receipt_id"},
                self._receipt_detail,
            ),
            "budget_detail": (
                "查看预算科目、额度、已用、余额、可报/待补/不可报金额与预算是否不足。",
                set(),
                self._budget_detail,
            ),
            "gap_detail": (
                "按缺口 ID 查看材料名称、所属单据、异常依据与补件口径。",
                {"gap_id"},
                self._gap_detail,
            ),
            "rule_detail": (
                "按规则编号查看规则名称与原文，供模型引用前核对。",
                {"rule_id"},
                self._rule_detail,
            ),
            "time_detail": (
                "按单据 ID 查看发生日、基准日、已过天数、90 日时限与补件截止。",
                {"receipt_id"},
                self._time_detail,
            ),
            "audit_candidates": (
                "列出全部单据的程序结论、异常标签、必需补件与金额，供模型写逐单说明前核对。",
                set(),
                self._audit_candidates,
            ),
        }

    def describe(self) -> list[dict[str, Any]]:
        return [
            {"name": name, "description": item[0], "parameters": sorted(item[1])}
            for name, item in self._tools.items()
        ]

    def call(self, name: str, args: dict[str, Any] | None = None) -> dict[str, Any]:
        if name not in self._tools:
            raise ToolNotFoundError(f"unknown tool: {name}")
        _description, expected, handler = self._tools[name]
        given = set((args or {}).keys())
        if given != expected:
            raise ToolArgumentError(
                f"{name} takes parameters {sorted(expected)}; got {sorted(given)}"
            )
        observation = handler(args or {})
        clean = json.loads(json.dumps(observation, ensure_ascii=False))
        return {
            "tool": name,
            "args": dict(sorted((args or {}).items())),
            "observation": clean,
            "observation_sha256": hashlib.sha256(
                json.dumps(clean, ensure_ascii=False, sort_keys=True).encode("utf-8")
            ).hexdigest(),
        }

    def _receipt(self, receipt_id: str) -> dict[str, Any]:
        for item in self.facts["items"]:
            if item["receipt_id"] == receipt_id:
                return item
        raise ToolArgumentError(f"unknown receipt_id: {receipt_id}")

    def _audit_overview(self, _args: dict[str, Any]) -> dict[str, Any]:
        facts = self.facts
        return {
            "case_id": facts["case_id"],
            "title": facts["title"],
            "as_of": facts["as_of"],
            "employee": facts["employee"],
            "company": facts["company"],
            "budget": facts["budget"],
            "counts": facts["counts"],
            "totals": facts["totals"],
            "anchors": list(facts["anchors"]),
            "resubmit_deadline": facts["resubmit_deadline"],
            "receipts": [
                {
                    "receipt_id": item["receipt_id"],
                    "category_label": item["category_label"],
                    "amount": item["amount_text"],
                    "verdict": item["verdict"],
                    "verdict_label": item["verdict_label"],
                    "findings": list(item["findings"]),
                    "required_docs": list(item["required_docs"]),
                }
                for item in facts["items"]
            ],
            "sources": list(facts["sources"]),
        }

    def _receipt_detail(self, args: dict[str, Any]) -> dict[str, Any]:
        item = self._receipt(str(args["receipt_id"]))
        return {
            "receipt": item,
            "rules": [
                {
                    "rule_id": spec.CODE_RULE[code],
                    "name": spec.RULE_INDEX[spec.CODE_RULE[code]]["name"],
                }
                for code in item["findings"]
            ],
        }

    def _budget_detail(self, _args: dict[str, Any]) -> dict[str, Any]:
        facts = self.facts
        return {
            "budget": facts["budget"],
            "totals": facts["totals"],
            "short": facts["budget"]["short"],
            "rule": spec.RULE_INDEX["E-BUD-01"],
            "threshold": (
                "可报与待补金额合计不得超过预算余额；不足时先办预算调整审批。"
            ),
        }

    def _gap_detail(self, args: dict[str, Any]) -> dict[str, Any]:
        gap_id = str(args["gap_id"])
        gap = next((item for item in self.facts["gaps"] if item["gap_id"] == gap_id), None)
        if gap is None:
            raise ToolArgumentError(f"unknown gap_id: {gap_id}")
        if gap["receipt_id"] == "预算":
            return {
                "gap": gap,
                "receipt": None,
                "rule": spec.RULE_INDEX["E-BUD-01"],
                "instruction": "补交预算调整审批单，确认新增额度后再提交本批单据。",
            }
        receipt = self._receipt(gap["receipt_id"])
        related = [
            {
                "rule_id": spec.CODE_RULE[code],
                "name": spec.RULE_INDEX[spec.CODE_RULE[code]]["name"],
                "label": spec.FINDING_CODES[code]["label"],
            }
            for code in receipt["findings"]
        ]
        return {
            "gap": gap,
            "receipt": receipt,
            "rules": related,
            "instruction": f"补交{gap['doc']}，并由报销人确认费用用途与经办人签字。",
        }

    def _rule_detail(self, args: dict[str, Any]) -> dict[str, Any]:
        rule_id = str(args["rule_id"])
        rule = spec.RULE_INDEX.get(rule_id)
        if rule is None:
            raise ToolArgumentError(f"unknown rule_id: {rule_id}")
        return {"rule": rule}

    def _time_detail(self, args: dict[str, Any]) -> dict[str, Any]:
        item = self._receipt(str(args["receipt_id"]))
        as_of = date.fromisoformat(self.facts["as_of"])
        occurred = date.fromisoformat(item["date"])
        elapsed = (as_of - occurred).days
        limit = int(self.facts["policy"].get("submit_days", spec.SUBMIT_DAYS))
        return {
            "receipt_id": item["receipt_id"],
            "date": item["date"],
            "as_of": self.facts["as_of"],
            "elapsed_days": elapsed,
            "submit_days": limit,
            "expired": elapsed > limit,
            "resubmit_deadline": self.facts["resubmit_deadline"],
            "rule": spec.RULE_INDEX["E-TIME-01"],
        }

    def _audit_candidates(self, _args: dict[str, Any]) -> dict[str, Any]:
        return {
            "as_of": self.facts["as_of"],
            "counts": dict(self.facts["counts"]),
            "totals": dict(self.facts["totals"]),
            "budget": dict(self.facts["budget"]),
            "resubmit_deadline": self.facts["resubmit_deadline"],
            "items": [
                {
                    "receipt_id": item["receipt_id"],
                    "seq": item["seq"],
                    "type_label": item["type_label"],
                    "category_label": item["category_label"],
                    "date": item["date"],
                    "amount": item["amount_text"],
                    "verdict": item["verdict"],
                    "verdict_label": item["verdict_label"],
                    "findings": list(item["findings"]),
                    "labels": list(item["labels"]),
                    "required_docs": list(item["required_docs"]),
                }
                for item in self.facts["items"]
            ],
        }


__all__ = [
    "TOOL_STEP_LIMIT",
    "TOOL_VERSION",
    "ToolArgumentError",
    "ToolError",
    "ToolNotFoundError",
    "ToolRegistry",
]
