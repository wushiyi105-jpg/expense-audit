"""Single-row BYOK settings for expense-audit."""

from __future__ import annotations

import base64
import contextlib
import datetime
import hashlib
import json
import os
import sqlite3
from pathlib import Path
from typing import Any

from expense_audit.domain.model import (
    ENV_API_KEY,
    ENV_BASE_URL,
    ENV_MODEL,
    ENV_TIMEOUT,
    ModelConfigError,
    ModelTimeoutError,
    probe_model,
)

MASK = 0x5A
SECRET = "expense-audit-local-settings-v1"

SCHEMA = """
CREATE TABLE IF NOT EXISTS expense_settings (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    base_url TEXT NOT NULL DEFAULT '',
    model TEXT NOT NULL DEFAULT '',
    api_key TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL
);
"""


def settings_path() -> Path:
    return Path(os.environ.get("EXPENSE_AUDIT_DB", "build/expense-audit.sqlite3"))


def _db_path() -> Path:
    path = settings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def _encrypt(value: str) -> str:
    if not value:
        return ""
    key = hashlib.sha256(SECRET.encode("utf-8")).digest()
    raw = bytes(
        byte ^ key[index % len(key)] ^ MASK for index, byte in enumerate(value.encode("utf-8"))
    )
    return base64.urlsafe_b64encode(raw).decode("ascii")


def _decrypt(value: str) -> str:
    if not value:
        return ""
    key = hashlib.sha256(SECRET.encode("utf-8")).digest()
    raw = base64.urlsafe_b64decode(value.encode("ascii"))
    return bytes(byte ^ key[index % len(key)] ^ MASK for index, byte in enumerate(raw)).decode(
        "utf-8"
    )


def _mask(key: str) -> str:
    return f"****{key[-4:]}" if key else ""


@contextlib.contextmanager
def _connect():
    conn = sqlite3.connect(_db_path())
    conn.row_factory = sqlite3.Row
    try:
        conn.executescript(SCHEMA)
        yield conn
        conn.commit()
    finally:
        conn.close()


def load_settings() -> dict[str, Any]:
    with _connect() as conn:
        row = conn.execute("SELECT * FROM expense_settings WHERE id = 1").fetchone()
    db_url = row["base_url"] if row else ""
    db_model = row["model"] if row else ""
    db_key = _decrypt(row["api_key"]) if row else ""
    return {
        "base_url": db_url or os.environ.get(ENV_BASE_URL, ""),
        "model": db_model or os.environ.get(ENV_MODEL, ""),
        "api_key": db_key or os.environ.get(ENV_API_KEY, ""),
        "key_masked": _mask(db_key or os.environ.get(ENV_API_KEY, "")),
        "source": "sqlite" if row and db_key else "env" if os.environ.get(ENV_API_KEY) else "none",
        "updated_at": row["updated_at"] if row else "",
    }


def settings_view() -> dict[str, Any]:
    current = load_settings()
    return {
        "base_url": current["base_url"],
        "model": current["model"],
        "key_masked": current["key_masked"],
        "source": current["source"],
        "updated_at": current["updated_at"],
    }


def apply_env() -> dict[str, Any]:
    current = load_settings()
    if current["base_url"]:
        os.environ[ENV_BASE_URL] = current["base_url"]
    if current["model"]:
        os.environ[ENV_MODEL] = current["model"]
    if current["api_key"]:
        os.environ[ENV_API_KEY] = current["api_key"]
    os.environ.setdefault(ENV_TIMEOUT, "20")
    return settings_view()


def save_settings(base_url: str, model: str, api_key: str) -> dict[str, Any]:
    base_url = (base_url or "").strip().rstrip("/")
    model = (model or "").strip()
    api_key = (api_key or "").strip()
    if not base_url or not base_url.startswith(("http://", "https://")):
        raise ModelConfigError("base_url must start with http:// or https://")
    if not model:
        raise ModelConfigError("model name is required")
    current = load_settings()
    if not api_key:
        api_key = current["api_key"]
    if not api_key:
        raise ModelConfigError("api_key is required on first save")
    now = datetime.datetime.now().astimezone().isoformat(timespec="seconds")
    with _connect() as conn:
        conn.execute(
            """
            INSERT INTO expense_settings (id, base_url, model, api_key, updated_at)
            VALUES (1,?,?,?,?)
            ON CONFLICT(id) DO UPDATE SET
                base_url=excluded.base_url, model=excluded.model,
                api_key=excluded.api_key, updated_at=excluded.updated_at
            """,
            (base_url, model, _encrypt(api_key), now),
        )
    apply_env()
    return settings_view()


def clear_key() -> dict[str, Any]:
    with _connect() as conn:
        conn.execute("DELETE FROM expense_settings WHERE id = 1")
    os.environ.pop(ENV_API_KEY, None)
    return settings_view()


def probe_saved() -> dict[str, Any]:
    try:
        result = probe_model()
    except ModelConfigError as exc:
        return {"status": "config", "detail": str(exc)}
    except ModelTimeoutError as exc:
        return {"status": "timeout", "detail": str(exc)}
    except Exception as exc:  # noqa: BLE001 - surface transport errors to the UI
        return {"status": "error", "detail": f"{type(exc).__name__}: {exc}"}
    return {"status": "ok", "detail": result["detail"], "requests": result["requests"]}


def dump_view() -> str:
    return json.dumps(settings_view(), ensure_ascii=False, sort_keys=True)


__all__ = [
    "apply_env",
    "clear_key",
    "dump_view",
    "load_settings",
    "probe_saved",
    "save_settings",
    "settings_view",
]
