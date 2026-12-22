"""Gemeinsame Testdaten - Schema wie echte Hermes-Exporte."""

from __future__ import annotations

import hashlib
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# Echte Exporte haben keinen Standardordner: nur ausdruecklich per SESSIONDELTA_REAL_DIR
# genannt (sonst ist REAL_DIR None und test_real_pairs.py wird uebersprungen).
REAL_DIR = Path(os.environ["SESSIONDELTA_REAL_DIR"]) if os.environ.get("SESSIONDELTA_REAL_DIR") else None


def uid(seed: str) -> str:
    return hashlib.md5(seed.encode("utf-8")).hexdigest()


def msg(mid: int, role: str, content: str, *, uid_seed: str | None = None,
        timestamp: float | None = None, compacted: int = 0, active: int = 1,
        tool_name: str | None = None, tool_calls=None, reasoning: str | None = None,
        **extra) -> dict:
    message = {
        "id": mid,
        "session_id": "local-test",
        "role": role,
        "content": content,
        "tool_call_id": None,
        "tool_calls": tool_calls,
        "tool_name": tool_name,
        "effect_disposition": None,
        "timestamp": timestamp if timestamp is not None else 1795000000.0 + mid,
        "token_count": None,
        "finish_reason": "stop" if role == "assistant" else None,
        "reasoning": reasoning,
        "reasoning_content": reasoning,
        "reasoning_details": None,
        "codex_reasoning_items": None,
        "codex_message_items": None,
        "platform_message_id": None,
        "observed": 1,
        "active": active,
        "compacted": compacted,
        "api_content": None,
        "display_kind": None,
        "display_metadata": None,
        "message_uid": uid(uid_seed if uid_seed is not None else f"m{mid}"),
        "absorbed_message_uids": None,
        "tool_call_uids": None,
        "tool_call_uid": None,
    }
    message.update(extra)
    return message


def convo(count: int, start_id: int = 100, start_time: float = 1795000000.0) -> list[dict]:
    out = []
    for i in range(count):
        role = "user" if i % 2 == 0 else "assistant"
        out.append(msg(start_id + i, role, f"Nachricht {start_id + i}", timestamp=start_time + i * 10))
    return out


def export(messages: list[dict], *, session_id: str = "local-test",
           exported_at: str = "2026-11-26T00:00:00.000Z", title: str = "Test") -> dict:
    return {
        "exported_at": exported_at,
        "session_id": session_id,
        "title": title,
        "session": None,
        "message_count": len(messages),
        "messages": messages,
    }


def write(path: Path, doc) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def snapshot(directory: Path) -> dict[str, tuple[int, int, str]]:
    """Dateiname -> (Groesse, mtime_ns, sha256) fuer Idempotenz-Tests."""
    out = {}
    for entry in sorted(directory.iterdir()):
        if entry.is_file():
            out[entry.name] = (entry.stat().st_size, entry.stat().st_mtime_ns,
                               hashlib.sha256(entry.read_bytes()).hexdigest())
    return out
