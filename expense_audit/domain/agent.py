"""Runtime Agent orchestration and confirmation replay for expense-audit."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from typing import Any

from expense_audit.domain import ai_settings, engine, store
from expense_audit.domain import model as model_mod
from expense_audit.domain.facts import canonical_digest, draft_text, full_facts
from expense_audit.domain.gate import GateFailure
from expense_audit.domain.plan import PlanError, replay_tools, run_agent_plan


class AgentError(RuntimeError):
    pass


class AgentTamperError(AgentError):
    pass


class AgentReplayError(AgentError):
    pass


Decider = Callable[[dict[str, Any], list[dict[str, Any]]], dict[str, Any]]


def _sha(value: Any) -> str:
    return hashlib.sha256(
        json.dumps(value, ensure_ascii=False, sort_keys=True).encode("utf-8")
    ).hexdigest()


def _build_record(
    case: dict[str, Any],
    facts: dict[str, Any],
    output: dict[str, Any],
    trace: list[dict[str, Any]],
) -> dict[str, Any]:
    report, package, gates = engine._render(facts, output)
    if not all(item["passed"] for item in gates):
        raise GateFailure(gates)
    plan_sha = _sha(trace)
    final_sha = _sha(output)
    proof = _sha({"plan": plan_sha, "final": final_sha, "facts": facts})
    report_id = engine.make_report_id(case, draft_text(case, facts))
    record: dict[str, Any] = {
        "report_id": report_id,
        "case_id": facts["case_id"],
        "title": facts["title"],
        "input_sha256": canonical_digest(case),
        "version": 1,
        "status": "model_validated",
        "counts": dict(facts["counts"]),
        "receipt_count": facts["counts"]["receipt_count"],
        "needs_info_count": facts["counts"]["needs_info_count"],
        "blocked_count": facts["counts"]["blocked_count"],
        "gap_total": facts["counts"]["gap_total"],
        "gates_passed": sum(1 for item in gates if item["passed"]),
        "gates_total": len(gates),
        "payload": output,
        "facts": facts,
        "gates": gates,
        "report": report,
        "package": package,
        "proof": proof,
        "edits": {},
        "updated_at": engine.now_iso(),
        "agent_plan": trace,
        "plan_sha256": plan_sha,
        "final_sha256": final_sha,
    }
    record["agent_summary"] = {
        "step_count": len(trace),
        "tool_calls": sum(1 for item in trace if item["action"] == "tool"),
    }
    return record


def run_agent_report(
    case: dict[str, Any], decide: Decider | None = None
) -> dict[str, Any]:
    ai_settings.apply_env()
    facts = full_facts(case)
    if decide is None:
        decide = decide_with_model(facts)
    output, trace = run_agent_plan(facts, facts["sources"], decide)
    record = _build_record(case, facts, output, trace)
    store.save(record, "agent_run")
    return record


def confirm_agent_report(report_id: str) -> dict[str, Any]:
    record = store.get(report_id)
    if record is None:
        raise engine.ReportMissingError(f"unknown report: {report_id}")
    if record["status"] == "confirmed":
        raise engine.AlreadyConfirmedError(f"{report_id} 已确认")
    input_plan = record.get("agent_plan") or []
    if not input_plan:
        raise AgentError("record has no agent plan")
    plan_sha = _sha(input_plan)
    final_sha = _sha(record["payload"])
    expected_proof = _sha({"plan": plan_sha, "final": final_sha, "facts": record["facts"]})
    if plan_sha != record.get("plan_sha256") or final_sha != record.get("final_sha256"):
        raise AgentTamperError("计划或终稿摘要与落库不一致，疑似篡改")
    if expected_proof != record.get("proof"):
        raise AgentTamperError("证明摘要不一致，疑似篡改")
    try:
        replay_tools(record["facts"], input_plan)
    except PlanError as exc:
        raise AgentReplayError(f"工具重放失败：{exc}") from exc
    report, package, gates = engine._render(record["facts"], record["payload"])
    if not all(item["passed"] for item in gates):
        raise GateFailure(gates)
    record = dict(record)
    record["version"] = int(record["version"]) + 1
    record["status"] = "confirmed"
    record["report"] = report
    record["package"] = package
    record["gates"] = gates
    record["gates_passed"] = sum(1 for item in gates if item["passed"])
    record["gates_total"] = len(gates)
    record["updated_at"] = engine.now_iso()
    store.save(record, "agent_confirm")
    return record


def build_agent_messages(facts: dict[str, Any], context: dict[str, Any]) -> list[dict[str, str]]:
    payload = model_mod.build_payload(facts["case"], facts)
    messages = model_mod.build_messages(payload)
    instructions = (
        "你在执行一个 tool-or-final 计划。每一步只能输出一个 JSON 对象，不要 Markdown。\n"
        "查证动作：{\"action\":\"tool\",\"tool\":\"<七工具之一>\",\"args\":{...},\"reason\":\"...\"}\n"
        "终稿动作：{\"action\":\"final\",\"output\":{...},\"reason\":\"...\"}\n"
        "最多 5 步；final 前必须已有至少两个不同工具的成功 observation；"
        "final.output 必须符合六字段契约，source_facts 六个数字必须与程序事实完全一致。\n"
        "当前进度：\n" + json.dumps(context, ensure_ascii=False)
    )
    return messages + [{"role": "user", "content": instructions}]


def decide_with_model(facts: dict[str, Any], transport: Any | None = None) -> Decider:
    runner = transport or model_mod.HttpTransport()

    def decide(context: dict[str, Any], _trace: list[dict[str, Any]]) -> dict[str, Any]:
        raw = runner.complete(build_agent_messages(facts, context))
        try:
            return json.loads(raw)
        except json.JSONDecodeError as exc:
            raise PlanError(f"model decision is not JSON: {exc}") from exc

    return decide


__all__ = [
    "AgentError",
    "AgentReplayError",
    "AgentTamperError",
    "build_agent_messages",
    "confirm_agent_report",
    "decide_with_model",
    "run_agent_report",
]
