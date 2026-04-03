from __future__ import annotations
import sqlite3
from dataclasses import dataclass
from datetime import date, datetime

@dataclass
class Event:
    ts: str
    app: str
    window_title: str

def insert_event(conn: sqlite3.Connection, e: Event) -> None:
    conn.execute(
        "INSERT INTO events(ts, app, window_title) VALUES (?, ?, ?)",
        (e.ts, e.app, e.window_title),
    )
    conn.commit()

def fetch_last_events(conn: sqlite3.Connection, limit: int = 20) -> list[Event]:
    rows = conn.execute(
        "SELECT ts, app, window_title FROM events ORDER BY ts DESC LIMIT ?",
        (limit,),
    ).fetchall()
    return [Event(*r) for r in rows]

def fetch_events_for_day(conn: sqlite3.Connection, day: date) -> list[Event]:
    day_str = day.isoformat()
    rows = conn.execute(
        "SELECT ts, app, window_title FROM events WHERE substr(ts,1,10)=? ORDER BY ts ASC",
        (day_str,),
    ).fetchall()
    return [Event(*r) for r in rows]

def upsert_daily_summary(conn: sqlite3.Connection, day: date, created_at: datetime, summary_md: str) -> None:
    conn.execute(
        """
        INSERT INTO daily_summaries(day, created_at, summary_markdown)
        VALUES (?, ?, ?)
        ON CONFLICT(day) DO UPDATE SET created_at=excluded.created_at, summary_markdown=excluded.summary_markdown
        """,
        (day.isoformat(), created_at.isoformat(timespec="seconds"), summary_md),
    )
    conn.commit()
