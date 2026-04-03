from __future__ import annotations

import os
import time
from datetime import datetime

from ..storage.nudge_suggestions import NudgeSuggestion, insert_nudge_suggestion, last_suggestion_for_key


def _cooldown_seconds() -> int:
    # default 180s
    try:
        v = int(os.getenv("NUDGE_COOLDOWN_SEC", "180") or 180)
    except Exception:
        v = 180
    return max(10, min(v, 3600))


def should_emit(conn, *, cooldown_key: str, now_iso: str) -> bool:
    last = last_suggestion_for_key(conn, cooldown_key)
    if not last:
        return True
    try:
        last_ts = datetime.fromisoformat(str(last.get("ts") or ""))
        now_ts = datetime.fromisoformat(str(now_iso))
        age = (now_ts - last_ts).total_seconds()
        return age >= float(_cooldown_seconds())
    except Exception:
        return True


def emit_suggestion(
    conn,
    *,
    now_iso: str,
    trigger_kind: str,
    cooldown_key: str,
    text: str,
    meta: dict,
) -> int:
    if not should_emit(conn, cooldown_key=cooldown_key, now_iso=now_iso):
        return 0
    return insert_nudge_suggestion(
        conn,
        NudgeSuggestion(
            ts=now_iso,
            trigger_kind=trigger_kind,
            cooldown_key=cooldown_key,
            text=text,
            meta=meta or {},
            seen=False,
        ),
    )


def build_idle_suggestion(process_name: str, idle_sec: int) -> str:
    return (
        "You seem idle in: "
        + (process_name or "unknown")
        + f" for ~{idle_sec}s.\n"
        + "If you're stuck: paste the last error, or try running tests, or narrow the goal into 1 concrete step."
    )


def build_ocr_hint_suggestion(process_name: str, ocr_excerpt: str) -> str:
    o = (ocr_excerpt or "").strip()
    o = o[:400]
    base = "I can see text on your screen" if o else "I couldn't read much text from your screen"
    return (
        base
        + (f" in {process_name}." if process_name else ".")
        + (f"\nOCR: {o}" if o else "")
    )


def build_error_suggestion(cmd: str, exit_code: int) -> str:
    return (
        "Command failed (exit="
        + str(exit_code)
        + "): "
        + (cmd or "<unknown>")
        + "\n"
        + "Next steps:\n"
        + "- Re-run with verbose output\n"
        + "- Paste the error tail here\n"
        + "- If tests: run the single failing test first"
    )
