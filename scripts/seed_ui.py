"""Seed a local SQLite DB for UI screenshots (no network, synthetic model)."""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from expense_audit.domain.agent import confirm_agent_report, run_agent_report  # noqa: E402
from expense_audit.domain.ai_settings import save_settings  # noqa: E402
from expense_audit.domain.facts import compute_facts  # noqa: E402
from expense_audit.domain.model import build_payload  # noqa: E402
from tests.fixture_model import build_output  # noqa: E402


def main() -> int:
    os.environ.setdefault("EXPENSE_AUDIT_DB", str(ROOT / "build" / "ui-smoke.sqlite3"))
    db = Path(os.environ["EXPENSE_AUDIT_DB"])
    if db.exists():
        db.unlink()
    case = json.loads((ROOT / "examples" / "expense-audit-case.json").read_text(encoding="utf-8"))
    facts = compute_facts(case)
    output = build_output(build_payload(case, facts))
    actions = [
        {"action": "tool", "tool": "audit_overview", "args": {}, "reason": "先看批次与金额锚点"},
        {
            "action": "tool",
            "tool": "receipt_detail",
            "args": {"receipt_id": "R-04"},
            "reason": "核对抬头发票、明细与异常标签",
        },
        {
            "action": "tool",
            "tool": "time_detail",
            "args": {"receipt_id": "R-04"},
            "reason": "核对发生日、90 日时限与补件截止",
        },
        {"action": "final", "output": output, "reason": "事实已核对，提交终稿"},
    ]
    record = run_agent_report(case, lambda _ctx, _trace: actions.pop(0))
    confirmed = confirm_agent_report(record["report_id"])
    save_settings("https://api.example.com/v1", "demo-model", "sk-demo-2026")
    print(
        json.dumps(
            {"report_id": record["report_id"], "version": confirmed["version"]},
            ensure_ascii=False,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
