"""Model payload and parsing tests (no real model calls)."""
from __future__ import annotations

import json

import pytest

from expense_audit.domain import model as model_mod
from expense_audit.domain import spec
from tests.fixture_model import build_output


def test_payload_carries_program_verdicts(case, facts) -> None:
    payload = model_mod.build_payload(case, facts)
    assert payload["rule_version"] == spec.RULE_VERSION
    assert payload["counts"]["receipt_count"] == 6
    assert payload["budget"]["short"] is True
    assert [row["receipt_id"] for row in payload["receipts"]] == [
        "R-01",
        "R-03",
        "R-04",
        "R-05",
        "R-06",
        "R-02",
    ]
    assert all("given_verdict" in row for row in payload["receipts"])
    assert payload["receipts"][0]["required_docs"] == ["重复报销说明", "标准超限说明"]
    assert payload["limits"]["summary"] == [spec.SUMMARY_MIN, spec.SUMMARY_MAX]
    assert "output_schema" in payload


def test_messages_have_system_and_user(case, facts) -> None:
    payload = model_mod.build_payload(case, facts)
    messages = model_mod.build_messages(payload)
    assert messages[0]["role"] == "system"
    assert messages[1]["role"] == "user"
    assert json.loads(messages[1]["content"])["task"] == "expense_audit"


def test_parse_output_accepts_valid_payload(case, facts) -> None:
    payload = model_mod.build_payload(case, facts)
    raw = json.dumps(build_output(payload), ensure_ascii=False)
    parsed = model_mod.parse_output(raw)
    assert set(parsed) == set(spec.OUTPUT_KEYS)
    assert len(parsed["findings"]) == 6


def test_parse_output_rejects_missing_key(case, facts) -> None:
    payload = model_mod.build_payload(case, facts)
    data = build_output(payload)
    data.pop("risks")
    with pytest.raises(model_mod.ModelOutputError) as error:
        model_mod.parse_output(json.dumps(data, ensure_ascii=False))
    assert "missing" in str(error.value)


def test_parse_output_rejects_extra_key(case, facts) -> None:
    payload = model_mod.build_payload(case, facts)
    data = build_output(payload)
    data["extra"] = "x"
    with pytest.raises(model_mod.ModelOutputError) as error:
        model_mod.parse_output(json.dumps(data, ensure_ascii=False))
    assert "extra" in str(error.value)


def test_parse_output_rejects_non_int_facts(case, facts) -> None:
    payload = model_mod.build_payload(case, facts)
    data = build_output(payload)
    data["source_facts"]["claim_total"] = "15420.00"
    with pytest.raises(model_mod.ModelOutputError):
        model_mod.parse_output(json.dumps(data, ensure_ascii=False))


def test_parse_output_rejects_bad_verdict(case, facts) -> None:
    payload = model_mod.build_payload(case, facts)
    data = build_output(payload)
    data["findings"][0]["verdict"] = "approved"
    with pytest.raises(model_mod.ModelOutputError):
        model_mod.parse_output(json.dumps(data, ensure_ascii=False))


def test_parse_output_rejects_invalid_json() -> None:
    with pytest.raises(model_mod.ModelOutputError):
        model_mod.parse_output("not json")


def test_http_transport_success(model_env, case, facts) -> None:
    transport = model_mod.HttpTransport()
    payload = model_mod.build_payload(case, facts)
    content = transport.complete(model_mod.build_messages(payload))
    parsed = model_mod.parse_output(content)
    assert parsed["source_facts"]["receipt_count"] == 6
    assert transport.requests == 1
    assert model_env.requests


def test_http_transport_status_error(model_env, case, facts) -> None:
    model_env.fail_status = 503
    transport = model_mod.HttpTransport()
    with pytest.raises(model_mod.ModelHTTPError):
        transport.complete(model_mod.build_messages(model_mod.build_payload(case, facts)))


def test_http_transport_timeout(model_env, case, facts, monkeypatch) -> None:
    model_env.delay = 1.5
    monkeypatch.setenv("EXPENSE_AUDIT_MODEL_TIMEOUT", "0.5")
    transport = model_mod.HttpTransport()
    with pytest.raises(model_mod.ModelTimeoutError):
        transport.complete(model_mod.build_messages(model_mod.build_payload(case, facts)))


def test_missing_config_raises(monkeypatch) -> None:
    for name in (
        "EXPENSE_AUDIT_MODEL_BASE_URL",
        "EXPENSE_AUDIT_MODEL_API_KEY",
        "EXPENSE_AUDIT_MODEL_NAME",
    ):
        monkeypatch.delenv(name, raising=False)
    with pytest.raises(model_mod.ModelConfigError):
        model_mod.HttpTransport()
