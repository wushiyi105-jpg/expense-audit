"""Tool-or-final plan engine for expense-audit stage C."""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

from expense_audit.domain.engine import _render
from expense_audit.domain.gate import GateFailure
from expense_audit.domain.tools import (
    TOOL_STEP_LIMIT,
    ToolArgumentError,
    ToolNotFoundError,
    ToolRegistry,
)


class PlanError(RuntimeError):
    pass


class PlanStepLimitError(PlanError):
    pass


Decider = Callable[[dict[str, Any], list[dict[str, Any]]], dict[str, Any]]


def _parse_action(raw: Any) -> dict[str, Any]:
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise PlanError(f"decision is not JSON: {exc}") from exc
    if not isinstance(raw, dict):
        raise PlanError("decision must be an object")
    action = raw.get("action")
    if action not in {"tool", "final"}:
        raise PlanError("action must be tool or final")
    if not isinstance(raw.get("reason"), str) or not raw["reason"].strip():
        raise PlanError("reason is required")
    if action == "tool":
        if set(raw) - {"action", "tool", "args", "reason"}:
            raise PlanError("tool step has unknown keys")
        if not isinstance(raw.get("tool"), str) or not raw["tool"].strip():
            raise PlanError("tool name is required")
        if not isinstance(raw.get("args"), dict):
            raise PlanError("tool args must be an object")
    else:
        if set(raw) - {"action", "output", "reason"}:
            raise PlanError("final step has unknown keys")
        if not isinstance(raw.get("output"), dict):
            raise PlanError("final output must be an object")
    return raw


def validate_output(facts: dict[str, Any], output: dict[str, Any]) -> list[dict[str, Any]]:
    _report, _package, gates = _render(facts, output)
    if not all(item["passed"] for item in gates):
        raise GateFailure(gates)
    return gates


def run_agent_plan(
    facts: dict[str, Any],
    sources: list[dict[str, Any]],
    decide: Decider,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Run one model turn per step, returning final output and replayable trace."""
    del sources
    registry = ToolRegistry(facts)
    trace: list[dict[str, Any]] = []
    used_tools: list[str] = []
    for step in range(1, TOOL_STEP_LIMIT + 1):
        context = {
            "case_id": facts["case_id"],
            "as_of": facts["as_of"],
            "counts": facts["counts"],
            "totals": facts["totals"],
            "budget": facts["budget"],
            "tools": registry.describe(),
            "step": step,
            "step_limit": TOOL_STEP_LIMIT,
            "used_tools": used_tools,
            "trace": trace,
        }
        action = _parse_action(decide(context, trace))
        if action["action"] == "tool":
            try:
                result = registry.call(action["tool"], action["args"])
            except (ToolNotFoundError, ToolArgumentError) as exc:
                raise PlanError(str(exc)) from exc
            used_tools.append(action["tool"])
            trace.append(
                {
                    "step": step,
                    "action": "tool",
                    "tool": action["tool"],
                    "args": action["args"],
                    "reason": action["reason"],
                    "ok": True,
                    "error": "",
                    "observation": result["observation"],
                    "observation_sha256": result["observation_sha256"],
                }
            )
            continue

        if not trace:
            raise PlanError("final before any successful tool")
        if len(set(used_tools)) < 2:
            raise PlanError("final requires at least two distinct tools")
        validate_output(facts, action["output"])
        trace.append(
            {
                "step": step,
                "action": "final",
                "tool": None,
                "args": {},
                "reason": action["reason"],
                "ok": True,
                "error": "",
                "output": action["output"],
            }
        )
        return action["output"], trace
    raise PlanStepLimitError(f"plan exceeded {TOOL_STEP_LIMIT} steps")


def replay_tools(facts: dict[str, Any], trace: list[dict[str, Any]]) -> None:
    registry = ToolRegistry(facts)
    for item in trace:
        if item.get("action") != "tool":
            continue
        result = registry.call(item["tool"], item.get("args") or {})
        expected = item.get("observation_sha256")
        if (
            result["observation"] != item.get("observation")
            or result["observation_sha256"] != expected
        ):
            raise PlanError(f"tool replay mismatch at step {item.get('step')}: {item.get('tool')}")


__all__ = [
    "PlanError",
    "PlanStepLimitError",
    "replay_tools",
    "run_agent_plan",
    "validate_output",
]
