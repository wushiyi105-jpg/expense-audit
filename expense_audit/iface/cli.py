"""Typer command line for expense audit."""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Annotated

import typer
from rich.console import Console
from rich.table import Table

from expense_audit import __version__
from expense_audit.domain import engine, spec, store
from expense_audit.domain import facts as facts_mod
from expense_audit.domain import gate as gate_mod
from expense_audit.domain import model as model_mod

app = typer.Typer(
    add_completion=False,
    help="报销补件核对：程序核验金额与合规，模型写归因与补件说明",
)
console = Console()

EXIT_INPUT = 2
EXIT_CONFIG = 3
EXIT_TIMEOUT = 4
EXIT_OUTPUT = 5
EXIT_EDIT = 6
EXIT_MISSING = 7
EXIT_LOCKED = 8
EXIT_GATE = 9
EXIT_HTTP = 10


def _fail(message: str, code: int) -> None:
    console.print(f"[red]{message}[/red]")
    raise typer.Exit(code)


def _load(path: Path) -> dict:
    try:
        return facts_mod.load_case(path)
    except (OSError, json.JSONDecodeError) as error:
        _fail(f"无法读取案件文件：{error}", EXIT_INPUT)
    except facts_mod.CaseValidationError as error:
        _fail(f"输入不合法：{error}", EXIT_INPUT)
    return {}


@app.command()
def intake(
    case: Annotated[Path, typer.Argument(help="案件 JSON 路径")],
    out: Annotated[Path | None, typer.Option("--out", help="草稿写出路径")] = None,
) -> None:
    """校验输入并输出程序核验摘要，不调用模型。"""
    payload = _load(case)
    try:
        draft = engine.build_draft(payload)
    except facts_mod.CaseValidationError as error:
        _fail(f"输入不合法：{error}", EXIT_INPUT)
    text = json.dumps(draft, ensure_ascii=False, indent=2) + "\n"
    if out:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text, encoding="utf-8")
        console.print(f"[green]已写出草稿：{out}[/green]")
    else:
        sys.stdout.write(text)


@app.command()
def run(
    case: Annotated[Path, typer.Argument(help="案件 JSON 路径")],
    out: Annotated[Path | None, typer.Option("--out", help="记录 JSON 写出路径")] = None,
) -> None:
    """调用运行时模型生成核对单并通过 24 项门禁。"""
    payload = _load(case)
    try:
        record = engine.run_report(payload)
    except model_mod.ModelConfigError as error:
        _fail(f"模型未配置：{error}", EXIT_CONFIG)
    except model_mod.ModelTimeoutError as error:
        _fail(f"模型超时：{error}", EXIT_TIMEOUT)
    except model_mod.ModelOutputError as error:
        _fail(f"模型输出不合规：{error}", EXIT_OUTPUT)
    except model_mod.ModelHTTPError as error:
        _fail(f"模型调用失败：{error}", EXIT_HTTP)
    except gate_mod.GateFailure as error:
        _fail(str(error), EXIT_GATE)
    console.print(
        f"[green]{record['report_id']}[/green] 单据 {record['counts']['receipt_count']}，"
        f"待补件 {record['counts']['needs_info_count']}，"
        f"不可报 {record['counts']['blocked_count']}，缺口 {record['counts']['gap_total']}，"
        f"门禁 {record['gates_passed']}/{record['gates_total']}"
    )
    if out:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(
            json.dumps(
                {
                    "report_id": record["report_id"],
                    "counts": record["counts"],
                    "totals": record["facts"]["totals"],
                    "gates": record["gates"],
                    "report": record["report"],
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )


@app.command()
def show(report_id: str) -> None:
    """打印核对单正文。"""
    record = store.get(report_id)
    if record is None:
        _fail(f"未找到报告：{report_id}", EXIT_MISSING)
    console.print(record["report"])


@app.command()
def export(report_id: str, fmt: str = typer.Option("md", "--format")) -> None:
    """导出 md / txt / json。"""
    record = store.get(report_id)
    if record is None:
        _fail(f"未找到报告：{report_id}", EXIT_MISSING)
    if fmt == "md":
        sys.stdout.write(record["report"])
    elif fmt == "txt":
        sys.stdout.write(record["package"])
    elif fmt == "json":
        sys.stdout.write(json.dumps(record["payload"], ensure_ascii=False, indent=2))
    else:
        _fail(f"不支持的格式：{fmt}", EXIT_INPUT)


@app.command()
def revise(
    report_id: str,
    edits: Annotated[Path, typer.Argument(help="编辑 JSON 路径")],
) -> None:
    """修改归因或摘要后重跑门禁。"""
    try:
        payload = json.loads(edits.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        _fail(f"无法读取编辑文件：{error}", EXIT_INPUT)
    try:
        record = engine.apply_edits(report_id, payload)
    except engine.ReportMissingError as error:
        _fail(str(error), EXIT_MISSING)
    except engine.AlreadyConfirmedError as error:
        _fail(str(error), EXIT_LOCKED)
    except engine.EditRejectedError as error:
        _fail(str(error), EXIT_EDIT)
    except gate_mod.GateFailure as error:
        _fail(str(error), EXIT_GATE)
    console.print(f"[green]已更新[/green] 门禁 {record['gates_passed']}/{record['gates_total']}")


@app.command()
def confirm(report_id: str) -> None:
    """校验证明并锁定报告。"""
    try:
        record = engine.confirm_report(report_id)
    except engine.ReportMissingError as error:
        _fail(str(error), EXIT_MISSING)
    except engine.AlreadyConfirmedError as error:
        _fail(str(error), EXIT_LOCKED)
    except engine.TamperError as error:
        _fail(str(error), EXIT_EDIT)
    except gate_mod.GateFailure as error:
        _fail(str(error), EXIT_GATE)
    console.print(f"[green]已确认[/green] {record['report_id']}")


@app.command()
def history(report_id: str) -> None:
    """打印审计轨迹。"""
    rows = store.history(report_id)
    if not rows:
        _fail(f"无轨迹：{report_id}", EXIT_MISSING)
    table = Table("动作", "时间")
    for row in rows:
        table.add_row(row["action"], row["created_at"])
    console.print(table)


@app.command()
def doctor() -> None:
    """检查版本、数据库与模型配置。"""
    sample = Path(__file__).resolve().parents[2] / "examples" / "expense-audit-case.json"
    configured = all(
        os.environ.get(name, "").strip()
        for name in (
            "EXPENSE_AUDIT_MODEL_BASE_URL",
            "EXPENSE_AUDIT_MODEL_API_KEY",
            "EXPENSE_AUDIT_MODEL_NAME",
        )
    )
    table = Table("项目", "值")
    table.add_row("版本", __version__)
    table.add_row("规则版本", spec.RULE_VERSION)
    table.add_row("数据库", str(store.db_path()))
    table.add_row("报告数", str(store.counts()["reports"]))
    table.add_row("样例", "ok" if sample.exists() else "missing")
    table.add_row("模型配置", "已配置" if configured else "未配置")
    console.print(table)
    if not sample.exists():
        raise typer.Exit(1)


if __name__ == "__main__":
    app()
