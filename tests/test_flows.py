"""End-to-end flows: engine, storage, CLI and web."""
from __future__ import annotations

import json
import sqlite3

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from expense_audit.domain import engine, store
from expense_audit.domain import gate as gate_mod
from expense_audit.iface.cli import app as cli_app
from expense_audit.iface.web import app as web_app
from tests.conftest import SAMPLE

runner = CliRunner()
client = TestClient(web_app)


def test_run_report_persists(case, model_env, store_db) -> None:
    record = engine.run_report(case)
    assert record["report_id"].startswith("EXP-")
    assert record["gates_passed"] == record["gates_total"] == 24
    assert record["status"] == "draft"
    assert record["counts"] == {
        "receipt_count": 6,
        "needs_info_count": 1,
        "blocked_count": 4,
        "gap_total": 9,
    }
    assert store.get(record["report_id"])["facts"]["totals"]["eligible"] == "1500.00"


def test_run_is_deterministic(case, model_env, store_db) -> None:
    first = engine.run_report(case)
    second = engine.run_report(case)
    assert first["report_id"] == second["report_id"]
    assert first["report"] == second["report"]
    assert first["proof"] == second["proof"]


def test_evidence_files_written(case, model_env, store_db, evidence_dir) -> None:
    record = engine.run_report(case)
    report_bytes = (evidence_dir / "report.md").read_bytes()
    assert b"\r\n" not in report_bytes
    assert report_bytes.decode("utf-8") == record["report"]
    package = (evidence_dir / "package.txt").read_bytes()
    assert b"\r\n" not in package
    summary = json.loads((evidence_dir / "summary.json").read_text(encoding="utf-8"))
    assert summary["gates"] == {"passed": 24, "total": 24}
    assert summary["totals"]["claim"] == "15420.00"
    assert summary["anchors"][0] == "单据 6 张"


def test_report_structure(case, model_env, store_db) -> None:
    record = engine.run_report(case)
    report = record["report"]
    assert "一、审核结论" in report and "八、规则与门禁" in report
    assert sum(1 for line in report.splitlines() if line.startswith("| P-")) == 6
    assert sum(1 for line in report.splitlines() if line.startswith("| G-")) == 9
    assert record["package"].startswith("package: ")


def test_confirm_locks_record(case, model_env, store_db) -> None:
    record = engine.run_report(case)
    confirmed = engine.confirm_report(record["report_id"])
    assert confirmed["status"] == "confirmed"
    with pytest.raises(engine.AlreadyConfirmedError):
        engine.confirm_report(record["report_id"])


def test_edit_attribution_reruns_gates(case, model_env, store_db) -> None:
    record = engine.run_report(case)
    text = (
        "差旅类单据经程序核验结论为不可报销，异常项为发票重复与超出费用标准，"
        "同一发票号码已出现两次，且住宿单价高于制度上限。"
    )
    updated = engine.apply_edits(record["report_id"], {"attributions": {"R-01": text}})
    assert text in updated["report"]
    assert updated["gates_passed"] == 24
    assert updated["edits"]["attributions"]["R-01"] == text


def test_unknown_edit_key_rejected(case, model_env, store_db) -> None:
    record = engine.run_report(case)
    with pytest.raises(engine.EditRejectedError):
        engine.apply_edits(record["report_id"], {"findings": []})


def test_unknown_receipt_edit_rejected(case, model_env, store_db) -> None:
    record = engine.run_report(case)
    with pytest.raises(engine.EditRejectedError):
        engine.apply_edits(record["report_id"], {"attributions": {"R-99": "无关说明"}})


def test_gate_breaking_edit_rejected(case, model_env, store_db) -> None:
    record = engine.run_report(case)
    with pytest.raises(gate_mod.GateFailure):
        engine.apply_edits(record["report_id"], {"attributions": {"R-01": "已办。"}})
    assert store.get(record["report_id"])["edits"] == {}


def test_missing_report(store_db) -> None:
    with pytest.raises(engine.ReportMissingError):
        engine.apply_edits("EXP-UNKNOWN", {"summary": "x" * 200})


def test_tampered_report_detected(case, model_env, store_db) -> None:
    record = engine.run_report(case)
    with sqlite3.connect(store_db) as connection:
        connection.execute(
            "UPDATE expense_audits SET report = report || '篡改' WHERE report_id = ?",
            (record["report_id"],),
        )
    with pytest.raises(engine.TamperError):
        engine.confirm_report(record["report_id"])


def test_history_actions(case, model_env, store_db) -> None:
    record = engine.run_report(case)
    engine.apply_edits(record["report_id"], {"summary": record["payload"]["summary"]})
    engine.confirm_report(record["report_id"])
    actions = [row["action"] for row in store.history(record["report_id"])]
    assert actions == ["draft", "edit", "confirm"]


def test_store_counts(case, model_env, store_db) -> None:
    record = engine.run_report(case)
    engine.confirm_report(record["report_id"])
    counts = store.counts()
    assert counts["reports"] == 1
    assert counts["confirmed"] == 1
    assert counts["gates_passed"] == 24


def test_web_health_and_intake(case) -> None:
    assert client.get("/healthz").json()["status"] == "ok"
    assert client.get("/").status_code == 200
    response = client.post("/intake", json=case)
    assert response.status_code == 200
    assert response.json()["status"] == "model_pending"


def test_web_intake_rejects_bad_case(case) -> None:
    broken = json.loads(json.dumps(case))
    broken["sources"] = []
    assert client.post("/intake", json=broken).status_code == 422


def test_web_report_flow(case, model_env, store_db) -> None:
    response = client.post("/reports", json=case)
    assert response.status_code == 200, response.text
    report_id = response.json()["report_id"]
    payload = client.get(f"/reports/{report_id}").json()
    assert len(payload["gates"]) == 24
    assert payload["counts"]["receipt_count"] == 6
    assert client.get("/page", params={"report_id": report_id}).status_code == 200
    assert client.get(f"/package/{report_id}").text.startswith("package:")
    receipts = client.get(f"/receipts/{report_id}").json()
    assert receipts[0]["receipt_id"] == "R-01"
    assert len(client.get(f"/gaps/{report_id}").json()) == 9
    assert client.get("/reports/EXP-NOPE").status_code == 404


def test_web_edits_and_confirm(case, model_env, store_db) -> None:
    report_id = client.post("/reports", json=case).json()["report_id"]
    bad = client.post("/edits", json={"report_id": report_id, "edits": {"nope": 1}})
    assert bad.status_code == 422
    short = client.post(
        "/edits",
        json={"report_id": report_id, "edits": {"summary": "补充说明：本批已完成审核。"}},
    )
    assert short.status_code == 409
    assert client.post("/confirm", json={"report_id": report_id}).status_code == 200
    assert client.post("/confirm", json={"report_id": report_id}).status_code == 409


def test_web_sample(case) -> None:
    payload = client.get("/sample").json()
    assert payload["case_id"] == case["case_id"]


def test_cli_run_without_model_config(store_db, monkeypatch) -> None:
    for name in (
        "EXPENSE_AUDIT_MODEL_BASE_URL",
        "EXPENSE_AUDIT_MODEL_API_KEY",
        "EXPENSE_AUDIT_MODEL_NAME",
    ):
        monkeypatch.delenv(name, raising=False)
    result = runner.invoke(cli_app, ["run", str(SAMPLE)])
    assert result.exit_code == 3


def test_cli_run_and_show(case, model_env, store_db) -> None:
    result = runner.invoke(cli_app, ["run", str(SAMPLE)])
    assert result.exit_code == 0, result.output
    assert "门禁 24/24" in result.output
    report_id = store.recent()[0]["report_id"]
    shown = runner.invoke(cli_app, ["show", report_id])
    assert shown.exit_code == 0
    assert "报销补件核对单" in shown.output
    assert runner.invoke(cli_app, ["show", "EXP-NOPE"]).exit_code == 7


def test_cli_confirm_missing(store_db) -> None:
    assert runner.invoke(cli_app, ["confirm", "EXP-NOPE"]).exit_code == 7


def test_cli_intake_and_doctor(store_db, tmp_path) -> None:
    out = tmp_path / "draft.json"
    result = runner.invoke(cli_app, ["intake", str(SAMPLE), "--out", str(out)])
    assert result.exit_code == 0, result.output
    assert json.loads(out.read_text(encoding="utf-8"))["status"] == "model_pending"
    doctor = runner.invoke(cli_app, ["doctor"])
    assert doctor.exit_code == 0
