from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Optional


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass(frozen=True)
class NudgeSuggestion:
    ts: str
    trigger_kind: str
    text: str
    cooldown_key: str
    meta: dict[str, Any]
    seen: bool = False


def ensure_nudge_suggestions_table(conn) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS nudge_suggestions (
          id INTEGER PRIMARY KEY AUTOINCREMENT,
          ts TEXT NOT NULL,
          trigger_kind TEXT NOT NULL,
          cooldown_key TEXT NOT NULL,
          text TEXT NOT NULL,
          meta_json TEXT NOT NULL DEFAULT '{}',
          seen INTEGER NOT NULL DEFAULT 0
        );
        """
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_nudge_suggestions_ts ON nudge_suggestions(ts);")
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_nudge_suggestions_cooldown_key_ts ON nudge_suggestions(cooldown_key, ts);"
    )


def insert_nudge_suggestion(conn, suggestion: NudgeSuggestion) -> int:
    ensure_nudge_suggestions_table(conn)
    ts = (suggestion.ts or "").strip() or _utc_now_iso()
    meta_json = json.dumps(suggestion.meta or {}, ensure_ascii=False)
    cur = conn.execute(
        """
        INSERT INTO nudge_suggestions (ts, trigger_kind, cooldown_key, text, meta_json, seen)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (
            ts,
            suggestion.trigger_kind,
            suggestion.cooldown_key,
            suggestion.text,
            meta_json,
            1 if suggestion.seen else 0,
        ),
    )
    return int(cur.lastrowid or 0)


def fetch_suggestions(conn, limit: int = 50, unseen_only: bool = False) -> list[dict[str, Any]]:
    ensure_nudge_suggestions_table(conn)
    limit = max(1, min(int(limit or 50), 200))
    if unseen_only:
        cur = conn.execute(
            """
            SELECT id, ts, trigger_kind, cooldown_key, text, meta_json, seen
            FROM nudge_suggestions
            WHERE seen = 0
            ORDER BY id DESC
            LIMIT ?
            """,
            (limit,),
        )
    else:
        cur = conn.execute(
            """
            SELECT id, ts, trigger_kind, cooldown_key, text, meta_json, seen
            FROM nudge_suggestions
            ORDER BY id DESC
            LIMIT ?
            """,
            (limit,),
        )

    out: list[dict[str, Any]] = []
    for id_, ts, trigger_kind, cooldown_key, text, meta_json, seen in (cur.fetchall() or []):
        meta = {}
        try:
            meta = json.loads(meta_json or "{}")
        except Exception:
            meta = {}
        out.append(
            {
                "id": int(id_ or 0),
                "ts": str(ts or ""),
                "trigger_kind": str(trigger_kind or ""),
                "cooldown_key": str(cooldown_key or ""),
                "text": str(text or ""),
                "meta": meta,
                "seen": bool(int(seen or 0)),
            }
        )
    return out


def mark_suggestions_seen(conn, ids: list[int]) -> int:
    ensure_nudge_suggestions_table(conn)
    ids = [int(x) for x in (ids or []) if int(x) > 0]
    if not ids:
        return 0
    q = ",".join(["?"] * len(ids))
    cur = conn.execute(f"UPDATE nudge_suggestions SET seen = 1 WHERE id IN ({q})", tuple(ids))
    return int(cur.rowcount or 0)


def last_suggestion_for_key(conn, cooldown_key: str) -> Optional[dict[str, Any]]:
    ensure_nudge_suggestions_table(conn)
    ck = (cooldown_key or "").strip()
    if not ck:
        return None
    cur = conn.execute(
        """
        SELECT id, ts, trigger_kind, cooldown_key, text, meta_json, seen
        FROM nudge_suggestions
        WHERE cooldown_key = ?
        ORDER BY id DESC
        LIMIT 1
        """,
        (ck,),
    )
    r = cur.fetchone()
    if not r:
        return None
    id_, ts, trigger_kind, cooldown_key, text, meta_json, seen = r
    meta = {}
    try:
        meta = json.loads(meta_json or "{}")
    except Exception:
        meta = {}
    return {
        "id": int(id_ or 0),
        "ts": str(ts or ""),
        "trigger_kind": str(trigger_kind or ""),
        "cooldown_key": str(cooldown_key or ""),
        "text": str(text or ""),
        "meta": meta,
        "seen": bool(int(seen or 0)),
    }
