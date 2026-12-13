# Expense Audit (expense-audit)

Pre-audit of employee reimbursement claims: turn a batch of travel, meal and office receipts into an **eligible amount, blocked reasons and a per-receipt supplement list** that finance can forward as-is.

This repository is the 39th independent project of the `next40-20261210` batch, not a generic chat wrapper.

## Stage

Stage C: the runtime model takes part in the core task, while all hard verdicts stay deterministic. Agents query seven read-only tools, then submit a six-field final; version 0.3.0 (Stage B baseline 0.2.0).

- Program computes: per-receipt verdict (pass / needs info / blocked), findings, amount totals, remaining budget, gaps and the resubmit deadline.
- Agent evidence: `audit_overview`, `receipt_detail`, `budget_detail`, `gap_detail`, `rule_detail`, `time_detail`, `audit_candidates`; at most 5 steps, and at least two distinct tools before final.
- Model writes: attribution for each finding, supplement instructions, risk notes and the overall summary. Every narrative is checked by 24 gates.
- Confirmation replay: recompute every tool observation sha256, plan hash and final hash; any mismatch is rejected.
- Missing model, timeout, invalid output or a failed gate fails loudly and never persists.

## Core model task

> Attribute detected reimbursement anomalies and write actionable supplement instructions

Formal artifact: reimbursement supplement checklist (Markdown report + machine-readable package).

## Quick start

```bash
pip install -e ".[dev]"
export EXPENSE_AUDIT_MODEL_BASE_URL=https://api.example.com/v1
export EXPENSE_AUDIT_MODEL_API_KEY=...
export EXPENSE_AUDIT_MODEL_NAME=...
python -m expense_audit intake examples/expense-audit-case.json --out build/draft.json
python -m expense_audit run examples/expense-audit-case.json
python -m expense_audit show EXP-XXXXXXXXXXXX
```

## Deterministic rules

| Finding | Rule | Severity |
| --- | --- | --- |
| not_reimbursable | receipt or no invoice → blocked | block |
| wrong_title | invoice title differs from company name → needs info | warn |
| duplicate_invoice | same invoice number twice → both blocked | block |
| expired | more than 90 days before the as-of date → blocked | block |
| over_standard | hotel > 500/night or meal > 100/day → needs info | warn |
| over_single_limit | single invoice > 5000 → needs info | warn |
| sum_mismatch | invoice amount differs from detail sum → needs info | warn |
| budget_exceeded | eligible + pending > remaining budget → needs info | warn |

Amounts are handled as integer cents. A single blocking finding makes the receipt blocked; otherwise any warning makes it needs info; otherwise it passes.

## Sample result

Six receipts in `examples/expense-audit-case.json`:

- claim 15420.00, eligible 1500.00, pending 6800.00, blocked 7120.00
- budget remaining 5000.00 → budget gap requires an adjustment approval
- 6 receipts, 1 needs info, 4 blocked, 9 supplement items, resubmit deadline 2026-12-21

See `README.md` for CLI/Web tables, configuration variables and the 24 gates.

Caspian Rhodes · GitHub @wushiyi105-jpg · BurkhardKellie@outlook.com
