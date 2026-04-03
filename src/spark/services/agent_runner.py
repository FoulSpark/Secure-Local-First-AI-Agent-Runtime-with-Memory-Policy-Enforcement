# =========================
# src/spark/services/agent_runner.py
# =========================
from __future__ import annotations

import json
import os
import subprocess
import sys
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Iterable, Optional


# --------
# Artifact contract
# --------
import re

_ARTIFACT_RE = re.compile(r"^ARTIFACT:\s*(.+?)\s*$", re.MULTILINE)


def parse_artifacts_from_stdout(stdout: str) -> list[str]:
    """
    Parse ARTIFACT: <path> lines from stdout. Returns normalized relative paths.
    Contract: ARTIFACT: calculator.html (no workspace/ prefix, no ..)
    """
    if not stdout or not stdout.strip():
        return []
    seen: set[str] = set()
    out: list[str] = []
    for m in _ARTIFACT_RE.finditer(stdout):
        raw = (m.group(1) or "").strip()
        p = raw.replace("\\", "/").strip()
        p = re.sub(r"^\./+", "", p)
        p = re.sub(r"^workspace/+", "", p)
        p = re.sub(r"^workspace/+workspace/+", "", p)
        if ".." in p or p.startswith("/") or (len(p) >= 2 and p[1] == ":"):
            continue
        if p and p not in seen:
            seen.add(p)
            out.append(p)
    return out


# --------
# Policy
# --------
@dataclass(frozen=True)
class AgentPolicy:
    workspace_dir: str
    timeout_sec: int = 30
    max_retries: int = 5
    allow_network: bool = False
    allow_delete: bool = False
    allow_git: bool = False
    allow_shell: bool = False


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")



# -------------------------
# Phase 3 DB schema helpers
# -------------------------

_LATEST_SCHEMA_VERSION = 1  # bump when you add new migrations


def _table_exists(conn, table: str) -> bool:
    r = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=? LIMIT 1",
        (table,),
    ).fetchone()
    return r is not None


def _table_columns(conn, table: str) -> set[str]:
    if not _table_exists(conn, table):
        return set()
    return {r[1] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()}


def _add_column_if_missing(conn, table: str, col: str, ddl: str) -> None:
    cols = _table_columns(conn, table)
    if col not in cols:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {ddl}")


def _ensure_runs_table(conn) -> None:
    """
    Create the agent_runs snapshot table if it doesn't exist.
    One row per run_id (latest snapshot).
    """
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS agent_runs (
          run_id      TEXT PRIMARY KEY,
          created_ts  TEXT NOT NULL,
          status      TEXT NOT NULL,
          attempt     INTEGER NOT NULL DEFAULT 0,
          cwd         TEXT NOT NULL DEFAULT '',
          prompt      TEXT NOT NULL,
          code        TEXT NOT NULL DEFAULT '',
          warnings    TEXT NOT NULL DEFAULT '[]',
          approvals   TEXT NOT NULL DEFAULT '{}',
          stdout      TEXT NOT NULL DEFAULT '',
          stderr      TEXT NOT NULL DEFAULT '',
          error       TEXT NOT NULL DEFAULT '',

          -- Phase 3: winner metadata (for candidates>1)
          winner_candidate INTEGER,
          candidates_total INTEGER,
          winner_score     INTEGER
        );
        """
    )

    # legacy DBs might be missing the newer winner fields
    _add_column_if_missing(conn, "agent_runs", "winner_candidate", "winner_candidate INTEGER")
    _add_column_if_missing(conn, "agent_runs", "candidates_total", "candidates_total INTEGER")
    _add_column_if_missing(conn, "agent_runs", "winner_score", "winner_score INTEGER")
    _add_column_if_missing(conn, "agent_runs", "artifacts_json", "artifacts_json TEXT NOT NULL DEFAULT '[]'")

    conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_agent_runs_created
        ON agent_runs(created_ts);
        """
    )


def _ensure_attempts_table(conn) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS agent_attempts (
          run_id      TEXT NOT NULL,
          attempt     INTEGER NOT NULL,
          created_ts  TEXT NOT NULL,
          status      TEXT NOT NULL,
          cwd         TEXT NOT NULL DEFAULT '',
          prompt      TEXT NOT NULL,
          code        TEXT NOT NULL DEFAULT '',
          warnings    TEXT NOT NULL DEFAULT '[]',
          approvals   TEXT NOT NULL DEFAULT '{}',
          stdout      TEXT NOT NULL DEFAULT '',
          stderr      TEXT NOT NULL DEFAULT '',
          error       TEXT NOT NULL DEFAULT '',

          candidate          INTEGER NOT NULL DEFAULT 1,
          candidate_attempt  INTEGER NOT NULL DEFAULT 1,
          candidate_score    INTEGER NOT NULL DEFAULT 0,

          outcome_reason     TEXT NOT NULL DEFAULT '{}',

          -- Phase 3: ranking
          rank_position      INTEGER NOT NULL DEFAULT 0,

          PRIMARY KEY (run_id, attempt, candidate, candidate_attempt)
        );
        """
    )

    # legacy DBs might be missing some Phase 3 columns
    _add_column_if_missing(conn, "agent_attempts", "candidate", "candidate INTEGER NOT NULL DEFAULT 1")
    _add_column_if_missing(conn, "agent_attempts", "candidate_attempt", "candidate_attempt INTEGER NOT NULL DEFAULT 1")
    _add_column_if_missing(conn, "agent_attempts", "candidate_score", "candidate_score INTEGER NOT NULL DEFAULT 0")
    _add_column_if_missing(conn, "agent_attempts", "outcome_reason", "outcome_reason TEXT NOT NULL DEFAULT '{}'")

    _add_column_if_missing(conn, "agent_attempts", "rank_position", "rank_position INTEGER NOT NULL DEFAULT 0")
    _add_column_if_missing(conn, "agent_attempts", "artifacts_json", "artifacts_json TEXT NOT NULL DEFAULT '[]'")

    conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_agent_attempts_run
        ON agent_attempts(run_id, attempt, candidate, candidate_attempt);
        """
    )

    conn.execute(
        """
        CREATE UNIQUE INDEX IF NOT EXISTS uq_agent_attempts_key
        ON agent_attempts(run_id, attempt, candidate, candidate_attempt);
        """
    )


def _ensure_memory_index_table(conn) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS memory_index (
          id          TEXT PRIMARY KEY,
          backend      TEXT NOT NULL,
          project      TEXT NOT NULL,
          type         TEXT NOT NULL,
          run_id       TEXT NOT NULL DEFAULT '',
          tags_json    TEXT NOT NULL DEFAULT '[]',
          created_ts   TEXT NOT NULL,
          metadata_json TEXT NOT NULL DEFAULT '{}',
          text          TEXT NOT NULL DEFAULT '',
          active        INTEGER NOT NULL DEFAULT 1,
          dedupe_key    TEXT NOT NULL DEFAULT ''
        );
        """
    )
    conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_memory_index_project_type
        ON memory_index(project, type, created_ts);
        """
    )
    conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_memory_index_project_created
        ON memory_index(project, created_ts);
        """
    )
    conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_memory_index_run
        ON memory_index(run_id);
        """
    )
    conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_memory_index_backend
        ON memory_index(backend);
        """
    )


def ensure_db_schema(conn) -> None:
    """
    Phase 3.5: versioned migrations using PRAGMA user_version.

    - Fresh DB: create tables and set user_version to LATEST.
    - Existing DB: apply missing migrations exactly once.
    - After that: calling ensure_db_schema is cheap/no-op.
    """
    cur = conn.execute("PRAGMA user_version;")
    row = cur.fetchone()
    v = int(row[0] or 0) if row else 0

    # Bump this when adding new migrations.
    LATEST = 5

    # Migration 1: core tables + columns needed through Phase 3.4/3.5
    if v < 1:
        _ensure_runs_table(conn)
        _ensure_attempts_table(conn)
        _ensure_memory_index_table(conn)

        # agent_runs winner metadata
        _add_column_if_missing(conn, "agent_runs", "winner_candidate", "INTEGER")
        _add_column_if_missing(conn, "agent_runs", "candidates_total", "INTEGER")
        _add_column_if_missing(conn, "agent_runs", "winner_score", "INTEGER")

        # agent_attempts explainability + ranking
        _add_column_if_missing(conn, "agent_attempts", "outcome_reason", "TEXT")
        _add_column_if_missing(conn, "agent_attempts", "rank_position", "INTEGER")

        # Set explicit version 1 so later migrations can build on it.
        conn.execute("PRAGMA user_version = 1;")
        conn.commit()

    # Migration 2: enrich memory_index for operator workflows (Phase 4.3)
    if v < 2:
        _ensure_memory_index_table(conn)
        # For existing DBs created under v1, add the new columns.
        _add_column_if_missing(conn, "memory_index", "metadata_json", "metadata_json TEXT NOT NULL DEFAULT '{}'")
        _add_column_if_missing(conn, "memory_index", "text", "text TEXT NOT NULL DEFAULT ''" )
        _add_column_if_missing(conn, "memory_index", "active", "active INTEGER NOT NULL DEFAULT 1" )
        _add_column_if_missing(conn, "memory_index", "dedupe_key", "dedupe_key TEXT NOT NULL DEFAULT ''" )

        conn.execute("PRAGMA user_version = 2;")
        conn.commit()

    # Migration 3: artifacts_json for first-class artifact workflow
    if v < 3:
        _add_column_if_missing(conn, "agent_runs", "artifacts_json", "artifacts_json TEXT NOT NULL DEFAULT '[]'")
        _add_column_if_missing(conn, "agent_attempts", "artifacts_json", "artifacts_json TEXT NOT NULL DEFAULT '[]'")
        conn.execute("PRAGMA user_version = 3;")
        conn.commit()

    # Migration 4: fix legacy agent_attempts primary key / unique indexes for multi-candidate runs.
    # Older databases may have:
    # - a primary key only on (run_id, attempt), and/or
    # - a UNIQUE index on (run_id, attempt),
    # which prevents inserting multiple candidates for the same attempt and causes
    # UNIQUE constraint errors when multi-candidate runs are executed.
    if v < 4:
        try:
            cur2 = conn.execute("PRAGMA table_info(agent_attempts);")
            rows = cur2.fetchall()
        except sqlite3.OperationalError:
            rows = []

        if rows:
            pk_cols = [r[1] for r in rows if int(r[5] or 0) > 0]
            # Legacy schema: primary key only on (run_id, attempt)
            if set(pk_cols) == {"run_id", "attempt"} and len(pk_cols) == 2:
                # Rename old table, create the new one with correct PK, and migrate rows.
                conn.execute("ALTER TABLE agent_attempts RENAME TO agent_attempts_v0;")
                _ensure_attempts_table(conn)
                conn.execute(
                    """
                    INSERT OR IGNORE INTO agent_attempts
                      (run_id, attempt, created_ts, status, cwd, prompt, code, warnings, approvals,
                       stdout, stderr, error,
                       candidate, candidate_attempt, candidate_score, outcome_reason, rank_position, artifacts_json)
                    SELECT
                      run_id, attempt, created_ts, status, cwd, prompt, code, warnings, approvals,
                      stdout, stderr, error,
                      1, 1, 0, '{}', 0, '[]'
                    FROM agent_attempts_v0;
                    """
                )
                conn.execute("DROP TABLE IF EXISTS agent_attempts_v0;")

        # Also drop any legacy UNIQUE index that enforces uniqueness on (run_id, attempt),
        # even if the primary key has already been fixed.
        try:
            idx_list = conn.execute("PRAGMA index_list(agent_attempts);").fetchall()
        except sqlite3.OperationalError:
            idx_list = []

        for idx in idx_list:
            # PRAGMA index_list: seq, name, unique, origin, partial
            idx_name = idx[1]
            is_unique = bool(int(idx[2] or 0))
            if not is_unique:
                continue
            try:
                cols = conn.execute(f"PRAGMA index_info({idx_name});").fetchall()
            except sqlite3.OperationalError:
                continue
            col_names = [c[2] for c in cols]
            if col_names == ["run_id", "attempt"]:
                conn.execute(f"DROP INDEX IF EXISTS {idx_name};")

        conn.execute(f"PRAGMA user_version = {LATEST};")
        conn.commit()

    # Migration 5: force-rebuild agent_attempts if it still has the old 2-col PRIMARY KEY
    # (run_id, attempt).  This can happen when user_version jumped to 4 but the
    # rename-and-recreate path in migration 4 was skipped because the PK check didn't
    # trigger (e.g. the sqlite_autoindex_ is created implicitly by SQLite for a PK
    # defined in the CREATE TABLE DDL and therefore doesn't appear in PRAGMA index_list
    # as a named index).
    try:
        pk_cols_now = [
            r[1]
            for r in conn.execute("PRAGMA table_info(agent_attempts);").fetchall()
            if int(r[5] or 0) > 0
        ]
    except Exception:
        pk_cols_now = []

    if pk_cols_now and set(pk_cols_now) != {"run_id", "attempt", "candidate", "candidate_attempt"}:
        # Old 2-col PK detected – rebuild the table with the correct 4-col PK.
        try:
            conn.execute("BEGIN;")
        except Exception:
            pass
        try:
            conn.execute("ALTER TABLE agent_attempts RENAME TO agent_attempts_legacy;")
            _ensure_attempts_table(conn)
            # Migrate existing rows; default candidate/candidate_attempt to 1.
            conn.execute(
                """
                INSERT OR IGNORE INTO agent_attempts
                  (run_id, attempt, created_ts, status, cwd, prompt, code,
                   warnings, approvals, stdout, stderr, error,
                   candidate, candidate_attempt, candidate_score,
                   outcome_reason, rank_position, artifacts_json)
                SELECT
                  run_id, attempt, created_ts, status,
                  COALESCE(cwd, ''), prompt, COALESCE(code, ''),
                  COALESCE(warnings, '[]'), COALESCE(approvals, '{}'),
                  COALESCE(stdout, ''), COALESCE(stderr, ''), COALESCE(error, ''),
                  COALESCE(candidate, 1), COALESCE(candidate_attempt, 1),
                  COALESCE(candidate_score, 0),
                  COALESCE(outcome_reason, '{}'), COALESCE(rank_position, 0),
                  COALESCE(artifacts_json, '[]')
                FROM agent_attempts_legacy;
                """
            )
            conn.execute("DROP TABLE IF EXISTS agent_attempts_legacy;")
            conn.execute(f"PRAGMA user_version = {LATEST};")
            conn.commit()
        except Exception:
            try:
                conn.execute("ROLLBACK;")
            except Exception:
                pass

    return

def _save_run(conn, row: dict[str, Any]) -> None:
    """
    Upsert into agent_runs table (latest snapshot).
    NOTE: Does NOT commit.
    """
    ensure_db_schema(conn)

    row.setdefault("attempt", 0)
    row.setdefault("cwd", "")
    row.setdefault("warnings", "[]")
    row.setdefault("approvals", "{}")
    row.setdefault("stdout", "")
    row.setdefault("stderr", "")
    row.setdefault("error", "")

    # Winner metadata (multi-candidate)
    row.setdefault("winner_candidate", None)
    row.setdefault("candidates_total", None)
    row.setdefault("winner_score", None)
    row.setdefault("artifacts_json", "[]")

    conn.execute(
        """
        INSERT INTO agent_runs
          (run_id, created_ts, status, attempt, cwd, prompt, code, warnings, approvals, stdout, stderr, error,
           winner_candidate, candidates_total, winner_score, artifacts_json)
        VALUES
          (:run_id, :created_ts, :status, :attempt, :cwd, :prompt, :code, :warnings, :approvals, :stdout, :stderr, :error,
           :winner_candidate, :candidates_total, :winner_score, :artifacts_json)
        ON CONFLICT(run_id) DO UPDATE SET
          created_ts=excluded.created_ts,
          status=excluded.status,
          attempt=excluded.attempt,
          cwd=excluded.cwd,
          prompt=excluded.prompt,
          code=excluded.code,
          warnings=excluded.warnings,
          approvals=excluded.approvals,
          stdout=excluded.stdout,
          stderr=excluded.stderr,
          error=excluded.error,
          winner_candidate=excluded.winner_candidate,
          candidates_total=excluded.candidates_total,
          winner_score=excluded.winner_score,
          artifacts_json=excluded.artifacts_json
        """,
        row,
    )




def _save_attempt(conn, row: dict[str, Any]) -> None:
    row.setdefault("attempt", 0)
    row.setdefault("cwd", "")
    row.setdefault("warnings", "[]")
    row.setdefault("approvals", "{}")
    row.setdefault("stdout", "")
    row.setdefault("stderr", "")
    row.setdefault("error", "")

    # artifacts_json: parse from stdout if not set
    if "artifacts_json" not in row or row["artifacts_json"] is None:
        arts = parse_artifacts_from_stdout(row.get("stdout", "") or "")
        row["artifacts_json"] = json.dumps(arts) if arts else "[]"
    elif not isinstance(row["artifacts_json"], str):
        row["artifacts_json"] = json.dumps(row["artifacts_json"])

    # C1/C2 defaults + force integer type
    row["candidate"] = int(row.get("candidate", 1) or 1)
    row["candidate_attempt"] = int(row.get("candidate_attempt", 1) or 1)
    row["candidate_score"] = int(row.get("candidate_score", 0) or 0)

    # Phase 3.2
    row.setdefault("outcome_reason", "{}")
    if not isinstance(row["outcome_reason"], str):
        row["outcome_reason"] = json.dumps(row["outcome_reason"])

    conn.execute(
        """
        INSERT INTO agent_attempts
          (run_id, attempt, created_ts, status, cwd, prompt, code, warnings, approvals, stdout, stderr, error,
           candidate, candidate_attempt, candidate_score, outcome_reason, artifacts_json)
        VALUES
          (:run_id, :attempt, :created_ts, :status, :cwd, :prompt, :code, :warnings, :approvals, :stdout, :stderr, :error,
           :candidate, :candidate_attempt, :candidate_score, :outcome_reason, :artifacts_json)
        ON CONFLICT(run_id, attempt, candidate, candidate_attempt) DO UPDATE SET
          created_ts=excluded.created_ts,
          status=excluded.status,
          cwd=excluded.cwd,
          prompt=excluded.prompt,
          code=excluded.code,
          warnings=excluded.warnings,
          approvals=excluded.approvals,
          stdout=excluded.stdout,
          stderr=excluded.stderr,
          error=excluded.error,
          candidate=excluded.candidate,
          candidate_attempt=excluded.candidate_attempt,
          candidate_score=excluded.candidate_score,
          outcome_reason=excluded.outcome_reason,
          artifacts_json=excluded.artifacts_json
        """,
        row,
    )


def get_attempts(conn, run_id: str) -> list[dict[str, Any]]:
    """
    Fetch attempt history for a run_id, ordered by attempt asc, then candidate asc, then candidate_attempt asc.
    """
    ensure_db_schema(conn)
    cur = conn.execute(
        """
        SELECT *
        FROM agent_attempts
        WHERE run_id=?
        ORDER BY attempt ASC, candidate ASC, candidate_attempt ASC
        """,
        (run_id,),
    )
    rows = cur.fetchall()
    if not rows:
        return []
    cols = [d[0] for d in cur.description]
    return [dict(zip(cols, r)) for r in rows]





def get_attempt(conn, run_id: str, attempt: int) -> Optional[dict[str, Any]]:
    """
    Fetch a single attempt row as a dict.
    Primary key is (run_id, attempt).
    """
    ensure_db_schema(conn)
    cur = conn.execute(
        """
        SELECT *
        FROM agent_attempts
        WHERE run_id=? AND attempt=?
        ORDER BY candidate ASC, candidate_attempt ASC
        LIMIT 1
        """,
        (run_id, int(attempt)),
    )
    row = cur.fetchone()
    if row is None:
        return None
    cols = [d[0] for d in cur.description]
    return dict(zip(cols, row))


def get_ranked_attempts(conn, run_id: str) -> list[dict[str, Any]]:
    """
    Return all attempts for run_id ordered by deterministic winner ranking.
    Ranking: candidate_score DESC, attempt ASC, candidate ASC, candidate_attempt ASC.
    """
    ensure_db_schema(conn)
    cur = conn.execute(
        """
        SELECT *
        FROM agent_attempts
        WHERE run_id=?
        ORDER BY
          candidate_score DESC,
          attempt ASC,
          candidate ASC,
          candidate_attempt ASC
        """,
        (run_id,),
    )
    rows = cur.fetchall()
    cols = [d[0] for d in cur.description]
    return [dict(zip(cols, r)) for r in rows]


def get_run(conn, run_id: str) -> Optional[dict[str, Any]]:
    ensure_db_schema(conn)
    cur = conn.execute("SELECT * FROM agent_runs WHERE run_id=?", (run_id,))
    r = cur.fetchone()
    if not r:
        return None
    cols = [d[0] for d in cur.description]
    return dict(zip(cols, r))


def get_last_needs_approval(conn) -> Optional[dict[str, Any]]:
    ensure_db_schema(conn)
    cur = conn.execute(
        "SELECT * FROM agent_runs WHERE status='needs_approval' ORDER BY created_ts DESC LIMIT 1"
    )
    r = cur.fetchone()
    if not r:
        return None
    cols = [d[0] for d in cur.description]
    return dict(zip(cols, r))


def list_runs(conn, limit: int = 50) -> list[dict[str, Any]]:
    ensure_db_schema(conn)
    limit = int(limit or 50)
    limit = max(1, min(limit, 200))
    cur = conn.execute(
        """
        SELECT run_id, created_ts, status, attempt, cwd, prompt
        FROM agent_runs
        ORDER BY created_ts DESC
        LIMIT ?
        """,
        (limit,),
    )
    rows = cur.fetchall()
    cols = [d[0] for d in cur.description]
    return [dict(zip(cols, r)) for r in rows]


# -------------------------
# Risk -> capability needs
# -------------------------
def classify_warnings(warnings: list[str]) -> dict:
    needs = {
        "network": False,
        "fs": False,           # legacy alias for workspace_fs
        "workspace_fs": False, # workspace-scoped filesystem access
        "delete": False,
        "git": False,
        "shell": False,
        "policy_block": False,
    }

    HARD_BLOCK_MARKERS = (
        "Path traversal attempt:",
        "Home expansion '~' is not allowed",
        "Absolute path usage detected",
        "SyntaxError: cannot analyze risk",
    )
    for w in warnings:
        if any(w.startswith(m) or m in w for m in HARD_BLOCK_MARKERS):
            needs["policy_block"] = True
            return needs

    for w in warnings:
        lw = w.lower()

        if lw.startswith("imports risky module: "):
            mod = lw.split("imports risky module: ", 1)[1].strip()
            if mod in {"requests", "socket", "urllib", "http"}:
                needs["network"] = True
            if mod in {"os", "pathlib"}:
                # Workspace-only filesystem access (and legacy fs alias)
                needs["workspace_fs"] = True
                needs["fs"] = True
            if mod == "shutil":
                needs["delete"] = True
            if mod == "subprocess":
                needs["shell"] = True

        elif lw.startswith("calls risky api: "):
            api = lw.split("calls risky api: ", 1)[1].strip()

            if api.startswith(("requests.", "urllib.", "http.", "socket.")):
                needs["network"] = True
            if api.startswith(("os.", "pathlib.")):
                # Workspace-only filesystem access (and legacy fs alias)
                needs["workspace_fs"] = True
                needs["fs"] = True
            if api.startswith(("shutil.", "os.remove", "os.unlink", "os.rmdir")):
                needs["delete"] = True
            if api.startswith(("subprocess.",)) or "powershell" in api or "cmd" in api:
                needs["shell"] = True
            if "git" in api:
                needs["git"] = True

    return needs


def policy_allows(policy: AgentPolicy, needs: dict, approvals: dict) -> bool:
    if needs.get("policy_block"):
        return False

    approvals = approvals or {}

    allowed_caps = {"network", "fs", "workspace_fs", "delete", "git", "shell", "policy_block"}
    for k, v in (needs or {}).items():
        if k not in allowed_caps and bool(v):
            return False

    # workspace_fs or legacy fs grant both allow workspace file I/O
    for cap in ("network", "fs", "workspace_fs", "delete", "git", "shell"):
        if bool(needs.get(cap)) and not bool(approvals.get(cap, False)):
            # Aliases: fs <-> workspace_fs
            if cap == "workspace_fs" and bool(approvals.get("fs", False)):
                continue
            if cap == "fs" and bool(approvals.get("workspace_fs", False)):
                continue
            return False

    if bool(needs.get("network")) and not policy.allow_network:
        return False
    if bool(needs.get("delete")) and not policy.allow_delete:
        return False
    if bool(needs.get("git")) and not policy.allow_git:
        return False
    if bool(needs.get("shell")) and not policy.allow_shell:
        return False

    return True


# -------------------------
# Subprocess env hardening
# -------------------------
_ENV_ALLOW_PREFIXES = (
    "PATH",
    "SYSTEMROOT",
    "WINDIR",
    "COMSPEC",
    "TEMP",
    "TMP",
    "PATHEXT",
    "NUMBER_OF_PROCESSORS",
    "PROCESSOR_ARCHITECTURE",
    "PROCESSOR_IDENTIFIER",
    "PYTHON",
    "VIRTUAL_ENV",
)

_ENV_DENY_KEYS = {
    "GEMINI_API_KEY",
    "GOOGLE_API_KEY",
    "OPENAI_API_KEY",
    "ANTHROPIC_API_KEY",
    "AZURE_OPENAI_API_KEY",
}


def build_safe_subprocess_env(
    *,
    allow_prefixes: Iterable[str] = _ENV_ALLOW_PREFIXES,
    deny_keys: Iterable[str] = _ENV_DENY_KEYS,
    extra: Optional[Dict[str, str]] = None,
) -> Dict[str, str]:
    deny = {k.upper() for k in deny_keys}
    env: Dict[str, str] = {}

    for k, v in os.environ.items():
        ku = k.upper()
        if ku in deny:
            continue
        if any(ku.startswith(pfx) for pfx in allow_prefixes):
            env[k] = v

    env.setdefault("PYTHONUTF8", "1")
    env.setdefault("PYTHONIOENCODING", "utf-8")

    if extra:
        env.update(extra)

    return env


def _sanitize_rel_cwd(cwd: Optional[str]) -> str:
    if not cwd:
        return ""
    c = cwd.strip()
    if not c:
        return ""

    # block absolute Windows and POSIX (and UNC)
    if c.startswith(("/", "\\")) or (len(c) >= 2 and c[1] == ":"):
        raise ValueError("cwd must be a relative path within workspace")

    parts = c.replace("\\", "/").split("/")
    if any(p == ".." for p in parts):
        raise ValueError("cwd may not contain '..'")

    if c.startswith("~"):
        raise ValueError("cwd may not start with '~'")

    return c.replace("\\", "/")


# -------------------------
# Sandbox execution
# -------------------------
def execute_python(
    policy: AgentPolicy,
    run_id: str,
    code: str,
    allow_imports: list[str],
    cwd: Optional[str] = None,
):
    """
    Writes payload + policy.json into workspace/_runs/<run_id>/ and executes sandbox_runner.
    Supports optional relative cwd (enforced to stay within workspace).
    """
    workspace_abs = str(Path(policy.workspace_dir).resolve())

    runs_dir = Path(workspace_abs) / "_runs" / run_id
    runs_dir.mkdir(parents=True, exist_ok=True)

    payload_path = runs_dir / "payload.py"
    policy_path = runs_dir / "policy.json"

    payload_path.write_text(code, encoding="utf-8")

    safe_cwd = _sanitize_rel_cwd(cwd)
    
    if safe_cwd:
        (Path(workspace_abs) / safe_cwd).mkdir(parents=True, exist_ok=True)

    policy_data = {
        "workspace_dir": workspace_abs,
        "allow_imports": allow_imports,
        "cwd": safe_cwd,
    }
    policy_path.write_text(json.dumps(policy_data, indent=2), encoding="utf-8")

    safe_env = build_safe_subprocess_env()

    # Inject workspace guard (sitecustomize) for defense-in-depth
    guard_dir = Path(workspace_abs) / ".spark_guard"
    guard_dir.mkdir(parents=True, exist_ok=True)
    from spark.security.workspace_guard import SITECUSTOMIZE_TEMPLATE
    (guard_dir / "sitecustomize.py").write_text(SITECUSTOMIZE_TEMPLATE, encoding="utf-8")
    safe_env["SPARK_WORKSPACE_ROOT"] = workspace_abs
    existing = safe_env.get("PYTHONPATH", "")
    sep = ";" if os.name == "nt" else ":"
    safe_env["PYTHONPATH"] = f"{guard_dir}{sep}{existing}" if existing else str(guard_dir)

    try:
        proc = subprocess.run(
            [
                sys.executable,
                "-m",
                "spark.security.sandbox_runner",
                str(payload_path),
                str(policy_path),
            ],
            capture_output=True,
            text=True,
            timeout=policy.timeout_sec,
            cwd=workspace_abs,
            env=safe_env,
        )

        if "SPARK_POLICY_VIOLATION" in (proc.stdout or "") or "SPARK_POLICY_VIOLATION" in (proc.stderr or ""):
            return proc.stdout, proc.stderr, "POLICY_VIOLATION"

        # If the sandbox process failed (SyntaxError, runtime exception, etc), surface it as `err`
        # so callers don't misclassify as EMPTY_OUTPUT.
        if int(getattr(proc, "returncode", 0) or 0) != 0:
            msg = (proc.stderr or "").strip() or (proc.stdout or "").strip() or f"Sandbox exited with code {proc.returncode}"
            return proc.stdout, proc.stderr, msg
        if proc.stderr and proc.stderr.strip():
            return proc.stdout, proc.stderr, "STDERR_OUTPUT"

        return proc.stdout, proc.stderr, None

    except subprocess.TimeoutExpired:
        return "", "", "Execution timed out"
    except Exception as e:
        return "", "", str(e)



