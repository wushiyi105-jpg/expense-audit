"""Contract tests for the expense audit skeleton and interfaces."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
from typer.testing import CliRunner

from expense_audit.domain import engine
from expense_audit.domain import facts as facts_mod
from expense_audit.domain.engine import CaseValidationError, build_draft, canonical_digest
from expense_audit.iface.cli import app
from expense_audit.iface.web import app as web_app

ROOT = Path(__file__).resolve().parents[1]
SAMPLE_PATH = ROOT / "examples" / "expense-audit-case.json"
runner = CliRunner()
client = TestClient(web_app)


def sample() -> dict[str, Any]:
    return json.loads(SAMPLE_PATH.read_text(encoding="utf-8"))


def test_sample_is_complete_and_labelled() -> None:
    case = sample()
    assert case["case_id"] == "EXP-AUDIT-2026-1211"
    assert len(case["facts"]["receipts"]) == 6
    assert case["sources"]
    facts_mod.validate_case(case)


def test_draft_reports_program_verdicts_without_model() -> None:
    draft = build_draft(sample())
    assert draft["status"] == "model_pending"
    assert draft["artifact_kind"] == "报销补件核对单"
    assert draft["hard_fact_summary"]["counts"] == {
        "receipt_count": 6,
        "needs_info_count": 1,
        "blocked_count": 4,
        "gap_total": 9,
    }
    assert draft["hard_fact_summary"]["totals"]["eligible"] == "1500.00"
    assert draft["receipt_ids"] == ["R-01", "R-03", "R-04", "R-05", "R-06", "R-02"]
    assert len(draft["input_sha256"]) == 64
    assert draft["report_id"].startswith("EXP-")


def test_missing_sources_is_rejected() -> None:
    case = sample()
    case["sources"] = []
    try:
        build_draft(case)
    except CaseValidationError as exc:
        assert "sources" in str(exc)
    else:
        raise AssertionError("empty sources must be rejected")


def test_budget_above_limit_is_rejected() -> None:
    case = sample()
    case["facts"]["budget"]["used"] = "25000.00"
    try:
        build_draft(case)
    except CaseValidationError as exc:
        assert "used" in str(exc)
    else:
        raise AssertionError("used above limit must be rejected")


def test_digest_is_stable() -> None:
    case = sample()
    assert canonical_digest(case) == canonical_digest(sample())
    assert engine.load_case(SAMPLE_PATH)["case_id"] == case["case_id"]


def test_cli_writes_draft(tmp_path: Path) -> None:
    out = tmp_path / "draft.json"
    result = runner.invoke(app, ["intake", str(SAMPLE_PATH), "--out", str(out)])
    assert result.exit_code == 0, result.output
    assert json.loads(out.read_text(encoding="utf-8"))["status"] == "model_pending"


def test_cli_doctor_reports_sample() -> None:
    result = runner.invoke(app, ["doctor"])
    assert result.exit_code == 0, result.output
    assert "EXP-RULE-2026.1" in result.output


def test_web_intake_rejects_empty_sources() -> None:
    case = sample()
    case["sources"] = []
    response = client.post("/intake", json=case)
    assert response.status_code == 422
    assert "sources" in response.json()["detail"]


def test_web_healthz_and_sample() -> None:
    health = client.get("/healthz")
    assert health.status_code == 200
    assert health.json()["rule_version"] == "EXP-RULE-2026.1"
    payload = client.get("/sample")
    assert payload.status_code == 200
    assert payload.json()["case_id"] == "EXP-AUDIT-2026-1211"
