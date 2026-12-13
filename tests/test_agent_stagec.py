"""Stage C tests: seven tools, plan guardrails, Agent replay, BYOK and pages."""
from __future__ import annotations

import sqlite3

import pytest
from fastapi.testclient import TestClient

from expense_audit.domain import agent as agent_mod
from expense_audit.domain import ai_settings, store
from expense_audit.domain.facts import full_facts
from expense_audit.domain.plan import PlanError, PlanStepLimitError, run_agent_plan
from expense_audit.domain.tools import (
    TOOL_STEP_LIMIT,
    ToolArgumentError,
    ToolNotFoundError,
    ToolRegistry,
)
from expense_audit.iface.web import app


def _tool(name: str, args: dict | None = None) -> dict:
    return {"action": "tool", "tool": name, "args": args or {}, "reason": "取证"}


def _final(output: dict) -> dict:
    return {"action": "final", "output": output, "reason": "交终稿"}


def test_tools_are_read_only_and_stable(case):
    facts = full_facts(case)
    registry = ToolRegistry(facts)
    names = [item["name"] for item in registry.describe()]
    assert names == [
        "audit_overview",
        "receipt_detail",
        "budget_detail",
        "gap_detail",
        "rule_detail",
        "time_detail",
        "audit_candidates",
    ]
    first = registry.call("audit_overview")
    second = registry.call("audit_overview")
    assert first["observation_sha256"] == second["observation_sha256"]
    detail = registry.call("receipt_detail", {"receipt_id": "R-01"})
    assert detail["observation"]["receipt"]["receipt_id"] == "R-01"
    assert registry.call("budget_detail")["observation"]["short"] is True
    assert registry.call("gap_detail", {"gap_id": facts["gaps"][0]["gap_id"]})
    assert registry.call("rule_detail", {"rule_id": "E-TIME-01"})["observation"]["rule"]["rule_id"]
    time_detail = registry.call("time_detail", {"receipt_id": "R-04"})
    assert time_detail["observation"]["expired"] is True
    assert registry.call("audit_candidates")["observation"]["items"]


def test_tool_argument_whitelist(case):
    registry = ToolRegistry(full_facts(case))
    with pytest.raises(ToolArgumentError):
        registry.call("audit_overview", {"extra": 1})
    with pytest.raises(ToolNotFoundError):
        registry.call("write_anything")
    with pytest.raises(ToolArgumentError):
        registry.call("receipt_detail", {"receipt_id": "R-99"})


def test_final_before_tool_rejected(case, output):
    facts = full_facts(case)
    with pytest.raises(PlanError):
        run_agent_plan(facts, facts["sources"], lambda _context, _trace: _final(output))


def test_single_tool_final_rejected(case, output):
    facts = full_facts(case)
    calls = {"n": 0}

    def decide(_context, _trace):
        calls["n"] += 1
        if calls["n"] <= 2:
            return _tool("audit_overview")
        return _final(output)

    with pytest.raises(PlanError):
        run_agent_plan(facts, facts["sources"], decide)


def test_step_limit(case):
    facts = full_facts(case)
    assert TOOL_STEP_LIMIT == 5
    with pytest.raises(PlanStepLimitError):
        run_agent_plan(
            facts,
            facts["sources"],
            lambda _context, _trace: _tool("audit_overview"),
        )


def test_agent_run_and_confirm(case, model_env, store_db):
    record = agent_mod.run_agent_report(case)
    assert record["status"] == "model_validated"
    assert record["gates_passed"] == 24
    assert len(record["agent_plan"]) == 4
    assert len({item["tool"] for item in record["agent_plan"] if item["action"] == "tool"}) == 3
    confirmed = agent_mod.confirm_agent_report(record["report_id"])
    assert confirmed["status"] == "confirmed"
    assert confirmed["version"] == 2
    history = [item["action"] for item in store.history(record["report_id"])]
    assert history == ["agent_run", "agent_confirm"]


def test_agent_payload_tamper_detected(case, model_env, store_db):
    record = agent_mod.run_agent_report(case)
    stored = store.get(record["report_id"])
    stored["payload"]["summary"] = "被篡改的终稿"
    store.save(stored, "tamper")
    with pytest.raises(agent_mod.AgentTamperError):
        agent_mod.confirm_agent_report(record["report_id"])


def test_agent_replay_mismatch(case, model_env, store_db):
    record = agent_mod.run_agent_report(case)
    stored = store.get(record["report_id"])
    stored["agent_plan"][0]["observation"]["counts"]["receipt_count"] = 99
    stored["plan_sha256"] = agent_mod._sha(stored["agent_plan"])
    stored["proof"] = agent_mod._sha(
        {
            "plan": stored["plan_sha256"],
            "final": agent_mod._sha(stored["payload"]),
            "facts": stored["facts"],
        }
    )
    store.save(stored, "tamper")
    with pytest.raises(agent_mod.AgentReplayError):
        agent_mod.confirm_agent_report(record["report_id"])


def test_byok_encryption_mask_and_clear(store_db):
    view = ai_settings.save_settings("https://example.com/v1", "demo-model", "sk-test-1234")
    assert view["key_masked"] == "****1234"
    assert ai_settings.settings_view()["key_masked"] == "****1234"
    assert ai_settings.load_settings()["api_key"] == "sk-test-1234"
    with sqlite3.connect(store_db) as conn:
        raw = conn.execute("SELECT api_key FROM expense_settings WHERE id = 1").fetchone()[0]
    assert "sk-test-1234" not in raw
    cleared = ai_settings.clear_key()
    assert cleared["key_masked"] == ""


def test_web_pages_and_route_contract(case, model_env, store_db):
    client = TestClient(app)
    custom_paths = {
        route.path
        for route in app.routes
        if route.path not in {"/openapi.json", "/docs", "/docs/oauth2-redirect", "/redoc"}
    }
    assert len(app.routes) - 4 == 26
    assert len(custom_paths) == 23
    pages = (
        "/",
        "/workbench",
        "/reports/page",
        "/intake/page",
        "/agent/page",
        "/settings/page",
        "/about",
    )
    for path in pages:
        response = client.get(path)
        assert response.status_code == 200, (path, response.text[:200])
    created = client.post("/agent/run", json={"case": case})
    assert created.status_code == 200, created.text
    report_id = created.json()["report_id"]
    assert client.get("/page", params={"report_id": report_id}).status_code == 200
    confirmed = client.post("/agent/confirm", json={"report_id": report_id})
    assert confirmed.status_code == 200, confirmed.text
    assert confirmed.json()["version"] == 2
    assert client.get("/api/agent").status_code == 200
    assert client.get("/runs").status_code == 200
    assert client.get("/healthz").status_code == 200
    settings = client.get("/settings")
    assert settings.status_code == 200
    assert client.post("/settings/probe").status_code == 200
