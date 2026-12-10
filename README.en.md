# 票据审核

财务报销前置审核. This repository is an independent task tool for the "政务/民生" domain, not a generic chat wrapper.

## Stage

Stage A: original repository skeleton. The runtime model path is not implemented yet. The CLI and Web entry points currently validate input, summarize deterministic facts, and emit a `model_pending` draft only. Stage B will add the real model call, confirmation, persistence, and export.

## Core model task

> 对核验异常与说明语义做归因并提出补充材料项

Formal artifact: 报销补件核对单

The model performs semantic judgement, evidence selection, attribution, routing, or generation. Amounts, ratios, thresholds, and eligibility are computed by code first and cannot be rewritten by the model. Missing model configuration, timeouts, invalid output, and unknown references keep an explicit failure state; they never fabricate success.

## Quick start

```bash
python -m venv .venv
. .venv/bin/activate
pip install -e ".[dev]"
python -m expense_audit intake --input examples/expense-audit-case.json --out draft.json
uvicorn expense_audit.iface.web:app --reload
```

## Author

Dazhao · GitHub @wushiyi105-jpg · 17382987315
