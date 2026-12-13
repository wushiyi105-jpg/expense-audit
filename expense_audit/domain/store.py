"""SQLite persistence for expense audit records."""

from __future__ import annotations

import json
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

SCHEMA = """
CREATE TABLE IF NOT EXISTS expense_audits (
    report_id TEXT PRIMARY KEY,
    case_id TEXT NOT NULL,
    title TEXT NOT NULL,
    input_sha256 TEXT NOT NULL,
    version TEXT NOT NULL,
    status TEXT NOT NULL,
    receipt_count INTEGER NOT NULL,
    needs_info_count INTEGER NOT NULL,
    blocked_count INTEGER NOT NULL,
    gap_total INTEGER NOT NULL,
    gates_passed INTEGER NOT NULL,
    gates_total INTEGER NOT NULL,
    payload TEXT NOT NULL,
    facts TEXT NOT NULL,
    gates TEXT NOT NULL,
    report TEXT NOT NULL,
    package TEXT NOT NULL,
    proof TEXT NOT NULL,
    edits TEXT NOT NULL,
    agent_plan TEXT NOT NULL DEFAULT '[]',
    plan_sha256 TEXT NOT NULL DEFAULT '',
    final_sha256 TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS expense_audit_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    report_id TEXT NOT NULL,
    action TEXT NOT NULL,
    created_at TEXT NOT NULL
);
"""


def db_path() -> Path:
    raw = os.environ.get("EXPENSE_AUDIT_DB", "").strip()
    return Path(raw) if raw else Path("build") / "expense-audit.sqlite3"


def _connect() -> sqlite3.Connection:
    path = db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path)
    connection.row_factory = sqlite3.Row
    connection.executescript(SCHEMA)
    columns = {
        row["name"] for row in connection.execute("PRAGMA table_info(expense_audits)")
    }
    for name, ddl in (
        ("agent_plan", "TEXT NOT NULL DEFAULT '[]'"),
        ("plan_sha256", "TEXT NOT NULL DEFAULT ''"),
        ("final_sha256", "TEXT NOT NULL DEFAULT ''"),
    ):
        if name not in columns:
            connection.execute(f"ALTER TABLE expense_audits ADD COLUMN {name} {ddl}")
    return connection


def _now() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def save(record: dict[str, Any], action: str) -> None:
    with _connect() as connection:
        connection.execute(
            """
            INSERT INTO expense_audits (
                report_id, case_id, title, input_sha256, version, status, receipt_count,
                needs_info_count, blocked_count, gap_total, gates_passed, gates_total,
                payload, facts, gates, report, package, proof, edits, agent_plan,
                plan_sha256, final_sha256, updated_at
            ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(report_id) DO UPDATE SET
                version=excluded.version, status=excluded.status,
                gates_passed=excluded.gates_passed, gates_total=excluded.gates_total,
                payload=excluded.payload, facts=excluded.facts, gates=excluded.gates,
                report=excluded.report, package=excluded.package, proof=excluded.proof,
                edits=excluded.edits, agent_plan=excluded.agent_plan,
                plan_sha256=excluded.plan_sha256, final_sha256=excluded.final_sha256,
                updated_at=excluded.updated_at
            """,
            (
                record["report_id"],
                record["case_id"],
                record["title"],
                record["input_sha256"],
                record["version"],
                record["status"],
                record["counts"]["receipt_count"],
                record["counts"]["needs_info_count"],
                record["counts"]["blocked_count"],
                record["counts"]["gap_total"],
                record["gates_passed"],
                record["gates_total"],
                json.dumps(record["payload"], ensure_ascii=False),
                json.dumps(record["facts"], ensure_ascii=False),
                json.dumps(record["gates"], ensure_ascii=False),
                record["report"],
                record["package"],
                record["proof"],
                json.dumps(record.get("edits", {}), ensure_ascii=False),
                json.dumps(record.get("agent_plan", []), ensure_ascii=False),
                record.get("plan_sha256", ""),
                record.get("final_sha256", ""),
                record["updated_at"],
            ),
        )
        connection.execute(
            "INSERT INTO expense_audit_history (report_id, action, created_at) VALUES (?,?,?)",
            (record["report_id"], action, _now()),
        )


def _row_to_record(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "report_id": row["report_id"],
        "case_id": row["case_id"],
        "title": row["title"],
        "input_sha256": row["input_sha256"],
        "version": row["version"],
        "status": row["status"],
        "counts": {
            "receipt_count": row["receipt_count"],
            "needs_info_count": row["needs_info_count"],
            "blocked_count": row["blocked_count"],
            "gap_total": row["gap_total"],
        },
        "gates_passed": row["gates_passed"],
        "gates_total": row["gates_total"],
        "payload": json.loads(row["payload"]),
        "facts": json.loads(row["facts"]),
        "gates": json.loads(row["gates"]),
        "report": row["report"],
        "package": row["package"],
        "proof": row["proof"],
        "edits": json.loads(row["edits"]),
        "agent_plan": json.loads(row["agent_plan"] or "[]"),
        "plan_sha256": row["plan_sha256"] or "",
        "final_sha256": row["final_sha256"] or "",
        "updated_at": row["updated_at"],
    }


def get(report_id: str) -> dict[str, Any] | None:
    with _connect() as connection:
        row = connection.execute(
            "SELECT * FROM expense_audits WHERE report_id = ?", (report_id,)
        ).fetchone()
    return _row_to_record(row) if row else None


def history(report_id: str) -> list[dict[str, str]]:
    with _connect() as connection:
        rows = connection.execute(
            "SELECT action, created_at FROM expense_audit_history WHERE report_id = ? ORDER BY id",
            (report_id,),
        ).fetchall()
    return [{"action": row["action"], "created_at": row["created_at"]} for row in rows]


def recent(limit: int = 20) -> list[dict[str, Any]]:
    with _connect() as connection:
        rows = connection.execute(
            "SELECT report_id, case_id, title, status, receipt_count, needs_info_count, "
            "blocked_count, gap_total, gates_passed, gates_total, updated_at "
            "FROM expense_audits ORDER BY updated_at DESC LIMIT ?",
            (limit,),
        ).fetchall()
    return [dict(row) for row in rows]


def counts() -> dict[str, int]:
    with _connect() as connection:
        row = connection.execute(
            "SELECT COUNT(*) AS total, "
            "SUM(CASE WHEN status = 'confirmed' THEN 1 ELSE 0 END) AS confirmed, "
            "SUM(gates_passed) AS gate_passed FROM expense_audits"
        ).fetchone()
    return {
        "reports": row["total"] or 0,
        "confirmed": row["confirmed"] or 0,
        "gates_passed": row["gate_passed"] or 0,
    }


def agent_stats() -> dict[str, int]:
    with _connect() as connection:
        runs = connection.execute(
            "SELECT COUNT(*) AS n FROM expense_audit_history WHERE action = 'agent_run'"
        ).fetchone()["n"]
        confirmed = connection.execute(
            "SELECT COUNT(*) AS n FROM expense_audit_history WHERE action = 'agent_confirm'"
        ).fetchone()["n"]
        tool_calls = 0
        for row in connection.execute(
            "SELECT agent_plan FROM expense_audits WHERE agent_plan <> '[]'"
        ).fetchall():
            try:
                tool_calls += sum(
                    1 for item in json.loads(row["agent_plan"]) if item.get("action") == "tool"
                )
            except (json.JSONDecodeError, TypeError):
                continue
    return {
        "agent_runs": int(runs or 0),
        "agent_confirmed": int(confirmed or 0),
        "tool_calls": tool_calls,
    }


def log(limit: int = 20) -> list[dict[str, Any]]:
    with _connect() as connection:
        rows = connection.execute(
            "SELECT report_id, action, created_at FROM expense_audit_history "
            "ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()
    return [dict(row) for row in rows]
