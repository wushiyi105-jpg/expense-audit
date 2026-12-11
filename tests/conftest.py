"""Shared fixtures for expense audit tests."""
from __future__ import annotations

import copy
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from expense_audit.domain import facts as facts_mod  # noqa: E402
from expense_audit.domain import gate as gate_mod  # noqa: E402
from expense_audit.domain import model as model_mod  # noqa: E402
from expense_audit.domain import render  # noqa: E402
from tests.fixture_model import StubModel, build_output  # noqa: E402

SAMPLE = ROOT / "examples" / "expense-audit-case.json"


@pytest.fixture
def sample_case() -> dict:
    return json.loads(SAMPLE.read_text(encoding="utf-8"))


@pytest.fixture
def case(sample_case) -> dict:
    return copy.deepcopy(sample_case)


@pytest.fixture
def facts(case) -> dict:
    return facts_mod.compute_facts(case)


@pytest.fixture
def output(case, facts) -> dict:
    return build_output(model_mod.build_payload(case, facts))


@pytest.fixture
def gates(case, facts, output) -> list[dict]:
    probe = render.render_report(case, facts, output, [])
    return gate_mod.run_gates(case, facts, output, probe)


@pytest.fixture
def report(case, facts, output, gates) -> str:
    return render.render_report(case, facts, output, gates)


@pytest.fixture
def stub() -> StubModel:
    with StubModel() as model:
        yield model


@pytest.fixture
def model_env(monkeypatch, stub) -> StubModel:
    monkeypatch.setenv("EXPENSE_AUDIT_MODEL_BASE_URL", stub.base_url)
    monkeypatch.setenv("EXPENSE_AUDIT_MODEL_API_KEY", "synthetic-key")
    monkeypatch.setenv("EXPENSE_AUDIT_MODEL_NAME", "synthetic-model")
    monkeypatch.setenv("EXPENSE_AUDIT_MODEL_TIMEOUT", "5")
    return stub


@pytest.fixture
def store_db(tmp_path, monkeypatch) -> Path:
    path = tmp_path / "expense-audit.sqlite3"
    monkeypatch.setenv("EXPENSE_AUDIT_DB", str(path))
    return path


@pytest.fixture
def evidence_dir(tmp_path, monkeypatch) -> Path:
    path = tmp_path / "evidence"
    monkeypatch.setenv("EXPENSE_AUDIT_SYNTHETIC_EVIDENCE", str(path))
    return path
