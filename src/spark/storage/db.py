from __future__ import annotations
import sqlite3

SCHEMA = """
PRAGMA journal_mode=WAL;

CREATE TABLE IF NOT EXISTS events (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts TEXT NOT NULL,
  app TEXT NOT NULL,
  window_title TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_events_ts ON events(ts);

CREATE TABLE IF NOT EXISTS daily_summaries (
  day TEXT PRIMARY KEY,
  created_at TEXT NOT NULL,
  summary_markdown TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS blocks (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  start_ts TEXT NOT NULL,
  end_ts TEXT NOT NULL,
  app TEXT NOT NULL,
  window_title TEXT NOT NULL,
  duration_sec INTEGER NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_blocks_start ON blocks(start_ts);

CREATE TABLE IF NOT EXISTS agent_runs (
  run_id TEXT PRIMARY KEY,
  created_ts TEXT NOT NULL,
  status TEXT NOT NULL,        -- pending | needs_approval | running | success | failed
  prompt TEXT NOT NULL,
  code TEXT,
  warnings TEXT,               -- JSON list
  approvals TEXT,              -- JSON dict
  stdout TEXT,
  stderr TEXT,
  error TEXT
);

CREATE INDEX IF NOT EXISTS idx_agent_runs_created ON agent_runs(created_ts);
"""
import sqlite3

def connect(db_path: str):
    conn = sqlite3.connect(db_path, check_same_thread=False, timeout=30)
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA synchronous=NORMAL;")
    return conn
