"""Synthetic model stub used by tests and the evidence script."""
from __future__ import annotations

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from expense_audit.domain import spec


def _attribution(item: dict) -> str:
    head = f"{item['category']}类单据经程序核验结论为{item['given_verdict_label']}"
    if item["finding_labels"]:
        tail = f"，异常项为{'、'.join(item['finding_labels'])}，须按规则说明成因并完成补正"
    else:
        tail = "，票据要素齐全，金额与费用明细一致，符合报销口径"
    text = head + tail
    if len(text) < spec.REASON_MIN:
        text += "，审核意见与费用报销管理办法保持一致"
    return text[: spec.REASON_MAX]


def _note(item: dict) -> str:
    docs = item["required_docs"]
    if not docs:
        return "材料齐全，无需补件，可直接进入付款审批流程。"
    joined = "、".join(docs)
    text = f"补交{joined}并确认费用用途与经办人签字。"
    if len(text) < spec.NOTE_MIN:
        text += "材料齐备后重新提交审核。"
    return text[: spec.NOTE_MAX]


def build_output(payload: dict) -> dict:
    counts = payload["counts"]
    receipts = payload["receipts"]
    eligible = int(round(float(payload["totals"]["eligible"]) * 100))
    claim = int(round(float(payload["totals"]["claim"]) * 100))
    findings = [
        {
            "receipt_id": item["receipt_id"],
            "verdict": item["given_verdict"],
            "attribution": _attribution(item),
            "supplement_note": _note(item),
        }
        for item in receipts
    ]
    if payload["budget"]["short"]:
        budget_doc = spec.FINDING_CODES["budget_exceeded"]["docs"][0]
        ids = [row["receipt_id"] for row in findings]
        target_id = "R-04" if "R-04" in ids else ids[-1]
        docs = next(row["required_docs"] for row in receipts if row["receipt_id"] == target_id)
        note = f"补交{'、'.join(docs)}，并补交{budget_doc}，确认额度后再提交。"
        for row in findings:
            if row["receipt_id"] == target_id:
                row["supplement_note"] = note[: spec.NOTE_MAX]
    risks = [
        {"level": "高", "text": "不可报单据涉及收据、逾期与重复发票，未补正前不得付款。"},
        {"level": "中", "text": "预算余额不足，需先完成预算调整审批再安排付款。"},
    ]
    summary = (
        "本批"
        + "，".join(payload["anchors"])
        + "。程序按报销规则完成发票合规、时限、抬头、重复、费用标准与预算核验，"
        "模型只补写逐单归因与补件说明；不可报单据须先补正发票或说明，"
        "待补件单据补齐材料后再进入付款流程，预算不足部分须先办理预算调整审批。"
    )
    return {
        "source_facts": {
            "receipt_count": counts["receipt_count"],
            "needs_info_count": counts["needs_info_count"],
            "blocked_count": counts["blocked_count"],
            "eligible_total": eligible,
            "gap_total": counts["gap_total"],
            "claim_total": claim,
        },
        "findings": findings,
        "risks": risks,
        "summary": summary,
    }


class StubModel:
    """Threaded OpenAI-compatible stub with failure injection."""

    def __init__(self) -> None:
        self.requests: list[dict] = []
        self.fail_status: int | None = None
        self.raw_content: str | None = None
        self.delay: float = 0.0
        model = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:  # noqa: N802
                length = int(self.headers.get("Content-Length", "0"))
                body = json.loads(self.rfile.read(length) or b"{}")
                model.requests.append(body)
                if model.delay:
                    time.sleep(model.delay)
                if model.fail_status:
                    self.send_response(model.fail_status)
                    self.end_headers()
                    self.wfile.write(b"upstream error")
                    return
                messages = body.get("messages", [])
                payload = json.loads(messages[-1]["content"])
                content = model.raw_content or json.dumps(build_output(payload), ensure_ascii=False)
                envelope = {"choices": [{"message": {"content": content}}]}
                data = json.dumps(envelope, ensure_ascii=False).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *args) -> None:
                return

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    @property
    def base_url(self) -> str:
        host, port = self.server.server_address[:2]
        return f"http://{host}:{port}/v1"

    def __enter__(self) -> StubModel:
        self.thread.start()
        return self

    def __exit__(self, *exc) -> None:
        self.server.shutdown()
        self.server.server_close()
