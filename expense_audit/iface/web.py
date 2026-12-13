"""FastAPI entry point for expense audit stage C."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, PlainTextResponse
from fastapi.templating import Jinja2Templates

from expense_audit import __version__
from expense_audit.domain import agent as agent_mod
from expense_audit.domain import ai_settings, engine, spec, store
from expense_audit.domain import facts as facts_mod
from expense_audit.domain import gate as gate_mod
from expense_audit.domain import model as model_mod
from expense_audit.domain import plan as plan_mod
from expense_audit.domain.tools import ToolRegistry

PACKAGE_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = Path(__file__).resolve().parents[2]
SAMPLE = REPO_ROOT / "examples" / "expense-audit-case.json"

app = FastAPI(title="报销补件核对", version=__version__)
templates = Jinja2Templates(directory=str(PACKAGE_ROOT / "templates"))


def _translate(error: Exception) -> HTTPException:
    if isinstance(error, engine.ReportMissingError):
        return HTTPException(status_code=404, detail=str(error))
    if isinstance(error, facts_mod.CaseValidationError):
        return HTTPException(status_code=422, detail=str(error))
    if isinstance(error, (model_mod.ModelConfigError, ai_settings.ModelConfigError)):
        return HTTPException(status_code=503, detail=str(error))
    if isinstance(error, model_mod.ModelTimeoutError):
        return HTTPException(status_code=504, detail=str(error))
    if isinstance(error, model_mod.ModelOutputError):
        return HTTPException(status_code=502, detail=str(error))
    if isinstance(
        error,
        (model_mod.ModelHTTPError, gate_mod.GateFailure, engine.AlreadyConfirmedError),
    ):
        return HTTPException(status_code=409, detail=str(error))
    if isinstance(error, engine.EditRejectedError):
        return HTTPException(status_code=422, detail=str(error))
    if isinstance(
        error,
        (plan_mod.PlanError, agent_mod.AgentReplayError, agent_mod.AgentTamperError),
    ):
        return HTTPException(status_code=409, detail=str(error))
    return HTTPException(status_code=500, detail=str(error))


def _sample_case() -> dict[str, Any]:
    return json.loads(SAMPLE.read_text(encoding="utf-8"))


@app.get("/", response_class=HTMLResponse)
def index(request: Request) -> HTMLResponse:
    return templates.TemplateResponse(
        request=request,
        name="index.html",
        context={
            "title": "报销补件核对",
            "difference": "程序核验金额、时限、抬头与预算，模型只写逐单归因与补件说明",
            "model_task": engine.MODEL_TASK,
            "artifact": engine.ARTIFACT_KIND,
            "rule_version": spec.RULE_VERSION,
            "counts": store.counts(),
            "recent": store.recent(10),
            "agent_stats": store.agent_stats(),
            "gates_total": len(spec.CHECK_LABELS),
            "version": __version__,
            "page": "home",
        },
    )


@app.get("/workbench", response_class=HTMLResponse)
def workbench(request: Request) -> HTMLResponse:
    return templates.TemplateResponse(
        request=request,
        name="workbench.html",
        context={
            "title": "工作台",
            "facts": facts_mod.full_facts(_sample_case()),
            "counts": store.counts(),
            "recent": store.recent(10),
            "agent_stats": store.agent_stats(),
            "gates_total": len(spec.CHECK_LABELS),
            "version": __version__,
            "page": "workbench",
        },
    )


@app.get("/reports/page", response_class=HTMLResponse)
def reports_page(request: Request) -> HTMLResponse:
    return templates.TemplateResponse(
        request=request,
        name="reports.html",
        context={
            "title": "报销台账",
            "recent": store.recent(50),
            "counts": store.counts(),
            "gates_total": len(spec.CHECK_LABELS),
            "page": "reports",
        },
    )


@app.get("/intake/page", response_class=HTMLResponse)
def intake_page(request: Request) -> HTMLResponse:
    sample = _sample_case()
    return templates.TemplateResponse(
        request=request,
        name="intake.html",
        context={
            "title": "报销录入",
            "sample": json.dumps(sample, ensure_ascii=False, indent=2),
            "sample_id": sample["case_id"],
            "version": __version__,
            "page": "intake",
        },
    )


@app.get("/agent/page", response_class=HTMLResponse)
def agent_page(request: Request) -> HTMLResponse:
    sample = _sample_case()
    facts = facts_mod.full_facts(sample)
    latest = None
    for row in store.recent(10):
        record = store.get(row["report_id"])
        if record and record.get("agent_plan"):
            latest = record
            break
    return templates.TemplateResponse(
        request=request,
        name="agent.html",
        context={
            "title": "Agent 运行",
            "sample_id": sample["case_id"],
            "tools": ToolRegistry(facts).describe(),
            "step_limit": 5,
            "stats": store.agent_stats(),
            "latest": latest,
            "gates_total": len(spec.CHECK_LABELS),
            "page": "agent",
        },
    )


@app.get("/about", response_class=HTMLResponse)
def about(request: Request) -> HTMLResponse:
    return templates.TemplateResponse(
        request=request,
        name="about.html",
        context={
            "title": "关于",
            "version": __version__,
            "rule_version": spec.RULE_VERSION,
            "schema_version": spec.SCHEMA_VERSION,
            "gates_total": len(spec.CHECK_LABELS),
            "model_task": engine.MODEL_TASK,
            "artifact": engine.ARTIFACT_KIND,
            "page": "about",
        },
    )


@app.post("/intake")
def intake(case: dict[str, Any]) -> dict[str, Any]:
    try:
        return engine.build_draft(case)
    except Exception as error:  # noqa: BLE001
        raise _translate(error) from error


@app.get("/reports")
def list_reports(limit: int = 20) -> list[dict[str, Any]]:
    return store.recent(limit)


@app.post("/reports")
def create_report(case: dict[str, Any]) -> dict[str, Any]:
    try:
        record = engine.run_report(case)
    except Exception as error:  # noqa: BLE001
        raise _translate(error) from error
    return {
        "report_id": record["report_id"],
        "counts": record["counts"],
        "gates": {"passed": record["gates_passed"], "total": record["gates_total"]},
    }


@app.get("/runs")
def runs(limit: int = 20) -> dict[str, Any]:
    return {"stats": store.agent_stats(), "recent": store.recent(limit)}


@app.get("/reports/{report_id}")
def report_payload(report_id: str) -> dict[str, Any]:
    record = store.get(report_id)
    if record is None:
        raise HTTPException(status_code=404, detail=f"unknown report: {report_id}")
    return {
        "report_id": record["report_id"],
        "status": record["status"],
        "counts": record["counts"],
        "payload": record["payload"],
        "gates": record["gates"],
        "agent_plan": record.get("agent_plan", []),
        "plan_sha256": record.get("plan_sha256", ""),
        "final_sha256": record.get("final_sha256", ""),
    }


@app.get("/page", response_class=HTMLResponse)
def page(request: Request, report_id: str) -> HTMLResponse:
    record = store.get(report_id)
    if record is None:
        raise HTTPException(status_code=404, detail=f"unknown report: {report_id}")
    return templates.TemplateResponse(
        request=request,
        name="card.html",
        context={
            "title": record["title"],
            "record": record,
            "summary": record["payload"]["summary"],
            "findings": record["payload"]["findings"],
            "risks": record["payload"]["risks"],
            "facts": record["facts"],
            "receipts": record["facts"]["items"],
            "gaps": record["facts"]["gaps"],
            "counts": record["facts"]["counts"],
            "totals": record["facts"]["totals"],
            "budget": record["facts"]["budget"],
            "gates": record["gates"],
            "anchors": record["facts"]["anchors"],
            "agent_plan": record.get("agent_plan", []),
            "page": "reports",
        },
    )


@app.get("/package/{report_id}", response_class=PlainTextResponse)
def package(report_id: str) -> str:
    record = store.get(report_id)
    if record is None:
        raise HTTPException(status_code=404, detail=f"unknown report: {report_id}")
    return record["package"]


@app.get("/receipts/{report_id}")
def receipts(report_id: str) -> list[dict[str, Any]]:
    record = store.get(report_id)
    if record is None:
        raise HTTPException(status_code=404, detail=f"unknown report: {report_id}")
    return record["facts"]["items"]


@app.post("/edits")
def edits(body: dict[str, Any]) -> dict[str, Any]:
    report_id = body.get("report_id")
    updates = body.get("edits")
    if not isinstance(report_id, str) or not isinstance(updates, dict):
        raise HTTPException(status_code=422, detail="report_id and edits are required")
    try:
        record = engine.apply_edits(report_id, updates)
    except Exception as error:  # noqa: BLE001
        raise _translate(error) from error
    return {
        "report_id": record["report_id"],
        "gates": {"passed": record["gates_passed"], "total": record["gates_total"]},
    }


@app.post("/confirm")
def confirm(body: dict[str, Any]) -> dict[str, Any]:
    report_id = body.get("report_id")
    if not isinstance(report_id, str):
        raise HTTPException(status_code=422, detail="report_id is required")
    try:
        record = engine.confirm_report(report_id)
    except Exception as error:  # noqa: BLE001
        raise _translate(error) from error
    return {"report_id": record["report_id"], "status": record["status"]}


@app.post("/agent/run")
def agent_run(body: dict[str, Any]) -> dict[str, Any]:
    case = body.get("case") if isinstance(body.get("case"), dict) else body
    try:
        record = agent_mod.run_agent_report(case)
    except Exception as error:  # noqa: BLE001
        raise _translate(error) from error
    return {
        "report_id": record["report_id"],
        "status": record["status"],
        "counts": record["counts"],
        "gates": {"passed": record["gates_passed"], "total": record["gates_total"]},
        "plan_sha256": record["plan_sha256"],
        "final_sha256": record["final_sha256"],
        "agent_plan": record["agent_plan"],
    }


@app.get("/api/agent")
def agent_status(limit: int = 10) -> dict[str, Any]:
    return {
        "stats": store.agent_stats(),
        "tools": 7,
        "step_limit": 5,
        "gates_total": len(spec.CHECK_LABELS),
        "recent": store.recent(limit),
    }


@app.post("/agent/confirm")
def agent_confirm(body: dict[str, Any]) -> dict[str, Any]:
    report_id = body.get("report_id")
    if not isinstance(report_id, str):
        raise HTTPException(status_code=422, detail="report_id is required")
    try:
        record = agent_mod.confirm_agent_report(report_id)
    except Exception as error:  # noqa: BLE001
        raise _translate(error) from error
    return {
        "report_id": record["report_id"],
        "status": record["status"],
        "version": record["version"],
        "gates": {"passed": record["gates_passed"], "total": record["gates_total"]},
    }


@app.get("/settings")
def settings_get() -> dict[str, Any]:
    return ai_settings.settings_view()


@app.post("/settings")
def settings_post(body: dict[str, Any]) -> dict[str, Any]:
    try:
        return ai_settings.save_settings(
            str(body.get("base_url", "")),
            str(body.get("model", "")),
            str(body.get("api_key", "")),
        )
    except Exception as error:  # noqa: BLE001
        raise _translate(error) from error


@app.delete("/settings")
def settings_delete() -> dict[str, Any]:
    return ai_settings.clear_key()


@app.post("/settings/probe")
def settings_probe() -> dict[str, Any]:
    return ai_settings.probe_saved()


@app.get("/settings/page", response_class=HTMLResponse)
def settings_page(request: Request) -> HTMLResponse:
    return templates.TemplateResponse(
        request=request,
        name="settings.html",
        context={"title": "模型设置", "settings": ai_settings.settings_view(), "page": "settings"},
    )


@app.get("/sample")
def sample() -> dict[str, Any]:
    if not SAMPLE.exists():
        raise HTTPException(status_code=404, detail="sample missing")
    return _sample_case()


@app.get("/healthz")
def healthz() -> dict[str, str]:
    return {"status": "ok", "version": __version__, "rule_version": spec.RULE_VERSION}
