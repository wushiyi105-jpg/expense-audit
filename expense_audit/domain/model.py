"""Runtime model client with a strict output contract."""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from typing import Any

from . import spec

ENV_BASE_URL = "EXPENSE_AUDIT_MODEL_BASE_URL"
ENV_API_KEY = "EXPENSE_AUDIT_MODEL_API_KEY"
ENV_MODEL = "EXPENSE_AUDIT_MODEL_NAME"
ENV_TIMEOUT = "EXPENSE_AUDIT_MODEL_TIMEOUT"


class ModelConfigError(RuntimeError):
    """Raised when the runtime model endpoint is not configured."""


class ModelTimeoutError(RuntimeError):
    """Raised when the model call exceeds the configured timeout."""


class ModelHTTPError(RuntimeError):
    """Raised when the model endpoint returns a non-200 response."""


class ModelOutputError(RuntimeError):
    """Raised when the model output breaks the schema."""


SYSTEM_PROMPT = (
    "你是企业报销审核助手。程序已逐张核对发票类型、抬头、时限、重复、费用标准与预算，"
    "并给出每张单据的结论与必需补件，这些结论不可更改。你的任务：1) 为每张单据写归因说明，"
    "解释触发了哪些异常、为什么会得到该结论，必须点明全部异常标签；2) 为需要补件的单据写补件说明，"
    "必须包含全部必需材料并给出可执行动作；3) 给出风险提示与总摘要。要求：结论、金额与补件清单"
    "必须与输入一致，不得新增或删除单据；数字只能来自输入白名单；不得作承诺性表述；只输出 JSON。"
)

OUTPUT_SCHEMA = {
    "source_facts": {key: "int" for key in spec.SOURCE_FACT_KEYS},
    "findings": [
        {
            "receipt_id": "str",
            "verdict": "pass|needs_info|blocked",
            "attribution": "str",
            "supplement_note": "str",
        }
    ],
    "risks": [{"level": "高|中|低", "text": "str"}],
    "summary": "str",
}


def build_payload(case: dict, facts: dict) -> dict:
    return {
        "task": "expense_audit",
        "rule_version": spec.RULE_VERSION,
        "company": case["facts"]["company"],
        "employee": case["facts"]["employee"],
        "as_of": case["as_of"],
        "budget": facts["budget"],
        "counts": facts["counts"],
        "totals": facts["totals"],
        "resubmit_deadline": facts["resubmit_deadline"],
        "anchors": facts["anchors"],
        "numbers": facts["numbers"],
        "rules": list(spec.RULES),
        "receipts": [
            {
                "receipt_id": item["receipt_id"],
                "type": item["type_label"],
                "category": item["category_label"],
                "date": item["date"],
                "amount": item["amount_text"],
                "given_verdict": item["verdict"],
                "given_verdict_label": item["verdict_label"],
                "findings": item["findings"],
                "finding_labels": item["labels"],
                "required_docs": item["required_docs"],
            }
            for item in facts["items"]
        ],
        "limits": {
            "attribution": [spec.REASON_MIN, spec.REASON_MAX],
            "supplement_note": [spec.NOTE_MIN, spec.NOTE_MAX],
            "risks": [spec.RISK_MIN, spec.RISK_MAX],
            "risk_text": [spec.RISK_TEXT_MIN, spec.RISK_TEXT_MAX],
            "summary": [spec.SUMMARY_MIN, spec.SUMMARY_MAX],
        },
        "required_actions": list(spec.ACTION_WORDS),
        "banned_terms": list(spec.BANNED_TERMS) + list(spec.FABRICATION_TERMS),
        "output_schema": OUTPUT_SCHEMA,
    }


def build_messages(payload: dict) -> list[dict[str, str]]:
    return [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": json.dumps(payload, ensure_ascii=False, sort_keys=True)},
    ]


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ModelOutputError(message)


def parse_output(content: str) -> dict[str, Any]:
    try:
        data = json.loads(content)
    except json.JSONDecodeError as error:
        raise ModelOutputError(f"output is not JSON: {error}") from error
    _require(isinstance(data, dict), "output must be a JSON object")
    keys = set(data)
    missing = set(spec.OUTPUT_KEYS) - keys
    extra = keys - set(spec.OUTPUT_KEYS)
    _require(not missing, f"output missing keys: {sorted(missing)}")
    _require(not extra, f"output has extra keys: {sorted(extra)}")

    facts = data["source_facts"]
    _require(isinstance(facts, dict), "source_facts must be an object")
    _require(set(facts) == set(spec.SOURCE_FACT_KEYS), "source_facts keys mismatch")
    for key in spec.SOURCE_FACT_KEYS:
        _require(isinstance(facts[key], int), f"source_facts.{key} must be int")

    findings = data["findings"]
    _require(isinstance(findings, list) and findings, "findings must be non-empty")
    for index, item in enumerate(findings):
        _require(isinstance(item, dict), f"findings[{index}] must be an object")
        _require(set(item) == set(spec.FINDING_KEYS), f"findings[{index}] keys mismatch")
        _require(isinstance(item["receipt_id"], str) and item["receipt_id"].strip(), "bad id")
        _require(item["verdict"] in spec.STATUSES, f"findings[{index}].verdict invalid")
        for field in ("attribution", "supplement_note"):
            _require(
                isinstance(item[field], str) and item[field].strip(),
                f"findings[{index}].{field} must be text",
            )

    risks = data["risks"]
    _require(isinstance(risks, list), "risks must be an array")
    for index, risk in enumerate(risks):
        _require(isinstance(risk, dict), f"risks[{index}] must be an object")
        _require(set(risk) == set(spec.RISK_KEYS), f"risks[{index}] keys mismatch")
        _require(risk["level"] in ("高", "中", "低"), f"risks[{index}].level invalid")
        _require(
            isinstance(risk["text"], str) and risk["text"].strip(),
            f"risks[{index}].text must be text",
        )

    _require(isinstance(data["summary"], str) and data["summary"].strip(), "summary required")
    return data


class HttpTransport:
    """Single-shot OpenAI-compatible chat completion transport."""

    def __init__(
        self,
        base_url: str | None = None,
        api_key: str | None = None,
        name: str | None = None,
        timeout: float | None = None,
    ) -> None:
        self.base_url = (base_url or os.environ.get(ENV_BASE_URL, "")).strip()
        self.api_key = (api_key or os.environ.get(ENV_API_KEY, "")).strip()
        self.name = (name or os.environ.get(ENV_MODEL, "")).strip()
        raw_timeout = timeout or os.environ.get(ENV_TIMEOUT, "").strip()
        self.timeout = float(raw_timeout) if raw_timeout else 45.0
        if not self.base_url or not self.api_key or not self.name:
            raise ModelConfigError(
                "configure EXPENSE_AUDIT_MODEL_BASE_URL, EXPENSE_AUDIT_MODEL_API_KEY "
                "and EXPENSE_AUDIT_MODEL_NAME"
            )
        if self.timeout <= 0:
            raise ModelConfigError("EXPENSE_AUDIT_MODEL_TIMEOUT must be positive")
        self.requests_made = 0
        self.requests = 0

    def complete(self, messages: list[dict[str, str]]) -> str:
        payload = {
            "model": self.name,
            "messages": messages,
            "temperature": 0.2,
            "response_format": {"type": "json_object"},
        }
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        url = self.base_url.rstrip("/") + "/chat/completions"
        request = urllib.request.Request(
            url,
            data=body,
            method="POST",
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.api_key}",
            },
        )
        self.requests += 1
        self.requests_made += 1
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                raw = response.read().decode("utf-8")
        except urllib.error.HTTPError as error:
            detail = error.read().decode("utf-8", "replace")[:300]
            raise ModelHTTPError(f"HTTP {error.code}: {detail}") from error
        except TimeoutError as error:
            raise ModelTimeoutError(f"model call timed out after {self.timeout}s") from error
        except urllib.error.URLError as error:
            reason = getattr(error, "reason", error)
            if isinstance(reason, TimeoutError):
                raise ModelTimeoutError(str(reason)) from error
            raise ModelHTTPError(f"connection failed: {reason}") from error
        try:
            envelope = json.loads(raw)
            content = envelope["choices"][0]["message"]["content"]
        except (json.JSONDecodeError, KeyError, IndexError, TypeError) as error:
            raise ModelOutputError("response envelope is not a chat completion") from error
        if not isinstance(content, str):
            raise ModelOutputError("message content must be a string")
        return content


def probe_model(transport: Any | None = None) -> dict[str, Any]:
    """One minimal request used by the BYOK connectivity check."""
    transport = transport or HttpTransport()
    messages = [
        {"role": "system", "content": "只回复 OK"},
        {"role": "user", "content": "OK"},
    ]
    content = transport.complete(messages)
    requests = getattr(transport, "requests_made", getattr(transport, "requests", 1))
    return {"status": "ok", "detail": content[:80], "requests": requests}


def call_model(payload: dict, transport: Any | None = None) -> tuple[dict, Any]:
    transport = transport or HttpTransport()
    content = transport.complete(build_messages(payload))
    return parse_output(content), transport
