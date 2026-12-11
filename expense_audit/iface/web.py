"""FastAPI entry point for expense audit."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, PlainTextResponse
from fastapi.templating import Jinja2Templates

from expense_audit import __version__
from expense_audit.domain import engine, spec, store
from expense_audit.domain import facts as facts_mod
from expense_audit.domain import gate as gate_mod
from expense_audit.domain import model as model_mod

PACKAGE_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = Path(__file__).resolve().parents[2]

app = FastAPI(title="报销补件核对", version=__version__)
templates = Jinja2Templates(directory=str(PACKAGE_ROOT / "templates"))


def _translate(error: Exception) -> HTTPException:
    if isinstance(error, engine.ReportMissingError):
        return HTTPException(status_code=404, detail=str(error))
    if isinstance(error, facts_mod.CaseValidationError):
        return HTTPException(status_code=422, detail=str(error))
    if isinstance(error, model_mod.ModelConfigError):
        return HTTPException(status_code=503, detail=str(error))
    if isinstance(error, model_mod.ModelTimeoutError):
        return HTTPException(status_code=504, detail=str(error))
    if isinstance(error, model_mod.ModelOutputError):
        return HTTPException(status_code=502, detail=str(error))
    if isinstance(error, (model_mod.ModelHTTPError, gate_mod.GateFailure)):
        return HTTPException(status_code=409, detail=str(error))
    if isinstance(error, engine.AlreadyConfirmedError):
        return HTTPException(status_code=409, detail=str(error))
    if isinstance(error, engine.EditRejectedError):
        return HTTPException(status_code=422, detail=str(error))
    return HTTPException(status_code=500, detail=str(error))


@app.get("/", response_class=HTMLResponse)
def index(request: Request) -> HTMLResponse:
    return templates.TemplateResponse(
        request=request,
        name="index.html",
        context={
            "title": "报销补件核对",
            "difference": "程序核验金额、时限、抬头与预算，模型只写归因与补件说明",
            "model_task": engine.MODEL_TASK,
            "artifact": engine.ARTIFACT_KIND,
            "rule_version": spec.RULE_VERSION,
            "counts": store.counts(),
            "recent": store.recent(10),
            "gates_total": len(spec.CHECK_LABELS),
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
    }


@app.get("/receipts/{report_id}")
def receipts(report_id: str) -> list[dict[str, Any]]:
    record = store.get(report_id)
    if record is None:
        raise HTTPException(status_code=404, detail=f"unknown report: {report_id}")
    return record["facts"]["items"]


@app.get("/gaps/{report_id}")
def gaps(report_id: str) -> list[dict[str, Any]]:
    record = store.get(report_id)
    if record is None:
        raise HTTPException(status_code=404, detail=f"unknown report: {report_id}")
    return record["facts"]["gaps"]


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
            "gates": record["gates"],
            "anchors": record["facts"]["anchors"],
        },
    )


@app.get("/package/{report_id}", response_class=PlainTextResponse)
def package(report_id: str) -> str:
    record = store.get(report_id)
    if record is None:
        raise HTTPException(status_code=404, detail=f"unknown report: {report_id}")
    return record["package"]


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


@app.get("/sample")
def sample() -> dict[str, Any]:
    path = REPO_ROOT / "examples" / "expense-audit-case.json"
    if not path.exists():
        raise HTTPException(status_code=404, detail="sample missing")
    return json.loads(path.read_text(encoding="utf-8"))


@app.get("/healthz")
def healthz() -> dict[str, str]:
    return {"status": "ok", "version": __version__, "rule_version": spec.RULE_VERSION}
