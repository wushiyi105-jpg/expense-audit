"""Produce synthetic stage C evidence for expense-audit."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from expense_audit.domain import spec, store  # noqa: E402
from expense_audit.domain.agent import (  # noqa: E402
    AgentTamperError,
    confirm_agent_report,
    decide_with_model,
    run_agent_report,
)
from expense_audit.domain.facts import compute_facts, full_facts  # noqa: E402
from expense_audit.domain.model import HttpTransport, build_payload  # noqa: E402
from expense_audit.domain.plan import PlanError, run_agent_plan  # noqa: E402
from tests.fixture_model import StubModel, build_output  # noqa: E402


def _actions(output: dict[str, Any]) -> list[dict[str, Any]]:
    return [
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


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default=str(ROOT / "build" / "agent-evidence"))
    args = parser.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    case = json.loads((ROOT / "examples" / "expense-audit-case.json").read_text(encoding="utf-8"))
    base = compute_facts(case)
    facts = full_facts(case)
    output = build_output(build_payload(case, base))
    stub = StubModel().start()
    os.environ.update(
        {
            "EXPENSE_AUDIT_MODEL_BASE_URL": stub.base_url,
            "EXPENSE_AUDIT_MODEL_API_KEY": "synthetic-key",
            "EXPENSE_AUDIT_MODEL_NAME": "synthetic-model",
            "EXPENSE_AUDIT_MODEL_TIMEOUT": "10",
            "EXPENSE_AUDIT_DB": str(out / "main.sqlite3"),
        }
    )
    summary: dict[str, Any] = {
        "schema": spec.SCHEMA_VERSION,
        "rule_version": spec.RULE_VERSION,
        "gateway": "synthetic-http",
    }
    try:
        stub.contents = [json.dumps(item, ensure_ascii=False) for item in _actions(output)]
        transport = HttpTransport()
        record = run_agent_report(case, decide_with_model(facts, transport))
        confirmed = confirm_agent_report(record["report_id"])
        summary.update(
            {
                "report_id": record["report_id"],
                "confirmed_version": confirmed["version"],
                "status": confirmed["status"],
                "steps": record["agent_summary"]["step_count"],
                "tools": [
                    item["tool"] for item in record["agent_plan"] if item["action"] == "tool"
                ],
                "gates": {
                    "passed": record["gates_passed"],
                    "total": record["gates_total"],
                },
                "plan_sha256": record["plan_sha256"],
                "final_sha256": record["final_sha256"],
                "proof_sha256": record["proof"],
                "report_sha256": hashlib.sha256(record["report"].encode("utf-8")).hexdigest(),
                "package_sha256": hashlib.sha256(record["package"].encode("utf-8")).hexdigest(),
                "replay": "pass",
            }
        )
        (out / "report.md").write_text(record["report"], encoding="utf-8", newline="\n")
        (out / "package.txt").write_text(record["package"], encoding="utf-8", newline="\n")

        stub.contents = [json.dumps(item, ensure_ascii=False) for item in _actions(output)]
        tampered = run_agent_report(case, decide_with_model(facts, HttpTransport()))
        stored = store.get(tampered["report_id"])
        assert stored is not None
        stored["payload"]["findings"][0]["attribution"] = "被篡改的归因说明"
        store.save(stored, "tamper")
        try:
            confirm_agent_report(stored["report_id"])
        except AgentTamperError:
            summary["tamper"] = "AgentTamperError"
        else:
            summary["tamper"] = "none"

        failures: list[str] = []
        try:
            run_agent_plan(
                facts,
                facts["sources"],
                lambda _ctx, _trace: {"action": "final", "output": output, "reason": "跳过工具"},
            )
        except PlanError as exc:
            failures.append("PlanError: " + str(exc))
        summary["failure_semantics"] = failures
        summary["http_requests"] = len(stub.requests)
    finally:
        stub.close()

    (out / "agent-summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
