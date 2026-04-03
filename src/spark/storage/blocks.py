from __future__ import annotations
import sqlite3
from dataclasses import dataclass
from datetime import date

@dataclass
class Block:
    start_ts: str
    end_ts: str
    app: str
    window_title: str
    duration_sec: int

def insert_block(conn: sqlite3.Connection, b: Block) -> None:
    conn.execute(
        "INSERT INTO blocks(start_ts, end_ts, app, window_title, duration_sec) VALUES (?, ?, ?, ?, ?)",
        (b.start_ts, b.end_ts, b.app, b.window_title, b.duration_sec),
    )
    conn.commit()

def fetch_blocks_for_day(conn: sqlite3.Connection, day: date) -> list[Block]:
    day_str = day.isoformat()
    rows = conn.execute(
        """
        SELECT start_ts, end_ts, app, window_title, duration_sec
        FROM blocks
        WHERE substr(start_ts,1,10)=?
        ORDER BY start_ts ASC
        """,
        (day_str,),
    ).fetchall()
    return [Block(*r) for r in rows]

def fetch_last_blocks(conn: sqlite3.Connection, limit: int = 20) -> list[Block]:
    rows = conn.execute(
        """
        SELECT start_ts, end_ts, app, window_title, duration_sec
        FROM blocks
        ORDER BY start_ts DESC
        LIMIT ?
        """,
        (limit,),
    ).fetchall()
    return [Block(*r) for r in rows]
