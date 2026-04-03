from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Optional


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass(frozen=True)
class ContextEvent:
    ts: str
    source: str
    kind: str
    payload: dict[str, Any]
    severity: str = "info"  # info|warn|error
    privacy_level: str = "safe"  # safe|sensitive
    dedupe_hash: Optional[str] = None


def ensure_context_events_table(conn) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS context_events (
          seq INTEGER PRIMARY KEY AUTOINCREMENT,
          ts TEXT NOT NULL,
          source TEXT NOT NULL,
          kind TEXT NOT NULL,
          severity TEXT NOT NULL DEFAULT 'info',
          privacy_level TEXT NOT NULL DEFAULT 'safe',
          dedupe_hash TEXT,
          payload_json TEXT NOT NULL
        );
        """
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_context_events_ts ON context_events(ts);")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_context_events_kind_ts ON context_events(kind, ts);")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_context_events_dedupe_hash ON context_events(dedupe_hash);")


def compute_dedupe_hash(*, source: str, kind: str, payload: dict[str, Any]) -> str:
    raw = json.dumps({"source": source, "kind": kind, "payload": payload}, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def insert_context_event(conn, event: ContextEvent) -> int:
    ensure_context_events_table(conn)
    ts = (event.ts or "").strip() or _utc_now_iso()
    payload_json = json.dumps(event.payload or {}, ensure_ascii=False)
    dh = (event.dedupe_hash or "").strip() or None

    cur = conn.execute(
        """
        INSERT INTO context_events (ts, source, kind, severity, privacy_level, dedupe_hash, payload_json)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (ts, event.source, event.kind, event.severity, event.privacy_level, dh, payload_json),
    )
    return int(cur.lastrowid or 0)


def fetch_last_events(conn, limit: int = 50) -> list[dict[str, Any]]:
    ensure_context_events_table(conn)
    limit = max(1, min(int(limit or 50), 200))
    cur = conn.execute(
        """
        SELECT seq, ts, source, kind, severity, privacy_level, dedupe_hash, payload_json
        FROM context_events
        ORDER BY seq DESC
        LIMIT ?
        """,
        (limit,),
    )
    out: list[dict[str, Any]] = []
    for seq, ts, source, kind, severity, privacy_level, dedupe_hash, payload_json in (cur.fetchall() or []):
        payload = {}
        try:
            payload = json.loads(payload_json or "{}")
        except Exception:
            payload = {}
        out.append(
            {
                "seq": int(seq or 0),
                "ts": str(ts or ""),
                "source": str(source or ""),
                "kind": str(kind or ""),
                "severity": str(severity or "info"),
                "privacy_level": str(privacy_level or "safe"),
                "dedupe_hash": str(dedupe_hash or "") or None,
                "payload": payload,
            }
        )
    return out


def fetch_last_event(conn) -> Optional[dict[str, Any]]:
    rows = fetch_last_events(conn, limit=1)
    return rows[0] if rows else None
