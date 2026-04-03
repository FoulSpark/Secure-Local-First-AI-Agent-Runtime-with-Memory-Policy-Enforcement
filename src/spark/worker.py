"""
Spark worker process - claims and executes jobs from the job queue.

Key design:
- API /agent/run enqueues jobs (status=queued) only.
- Worker claims jobs from SQLite job_queue and executes them.
- Worker writes agent_attempts + agent_runs snapshots using api_server helpers,
  then calls api._finalize_run() to rank + set winner fields + auto-learn.
- NO dependency on a non-existent api._execute_agent_run_for_worker().
"""

from __future__ import annotations

import os
import json
import time
import signal
import logging
import argparse
import random
import socket
import platform
import threading
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone, timedelta
from typing import Optional, Dict, Any, List

from .storage.db import connect
from .services.agent_runner import ensure_db_schema

log = logging.getLogger(__name__)


# -------------------------
# Queue status vocabulary (distinct from run statuses)
# -------------------------
Q_QUEUED = "queued"
Q_RUNNING = "running"
Q_DONE = "done"
Q_FAILED = "failed"
Q_CANCELED = "canceled"
Q_NEEDS = "needs"
Q_BLOCKED = "blocked"


# -------------------------
# Logging
# -------------------------
def _configure_logging(verbose: bool = False) -> None:
    level = logging.DEBUG if verbose else logging.INFO
    logging.basicConfig(
        level=level,
        format="%(asctime)s [%(levelname)s] %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )


# -------------------------
# Time helpers (lexicographically sortable)
# -------------------------
def _utc_now_iso_seconds() -> str:
    # sqlite string comparison works if we keep a stable sortable format
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def _utc_minus_seconds_iso_seconds(seconds: int) -> str:
    seconds = int(seconds or 0)
    if seconds < 0:
        seconds = 0
    dt = datetime.now(timezone.utc) - timedelta(seconds=seconds)
    return dt.strftime("%Y-%m-%d %H:%M:%S")


# -------------------------
# DB path + connection
# -------------------------
def _db_path() -> str:
    env_path = ((os.getenv("SPARK_DB_PATH") or "").strip() or (os.getenv("DB_PATH") or "").strip())
    if env_path:
        return env_path

    # best-effort: fall back to api_server STATE if imported in-process
    try:
        from . import api_server as api  # noqa

        p = str(getattr(getattr(api, "STATE", None), "db_path", "") or "").strip()
        if p:
            return p
    except Exception:
        pass

    return "spark.db"


def db():
    return connect(_db_path())


def _ensure_worker_heartbeats_table(conn) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS worker_heartbeats (
          worker_id TEXT PRIMARY KEY,
          last_seen_ts TEXT NOT NULL,
          pid INTEGER,
          hostname TEXT,
          version TEXT,
          meta_json TEXT
        );
        """
    )


def _heartbeat_upsert(conn, *, worker_id: str) -> None:
    now_iso = datetime.now(timezone.utc).isoformat()
    pid = None
    try:
        pid = int(os.getpid())
    except Exception:
        pid = None
    host = None
    try:
        host = socket.gethostname()
    except Exception:
        host = None

    _ensure_worker_heartbeats_table(conn)

    version = (os.getenv("SPARK_WORKER_VERSION") or os.getenv("SPARK_VERSION") or "").strip() or None
    meta = {
        "python": platform.python_version(),
        "platform": platform.platform(),
        "lease_seconds": int(os.getenv("SPARK_WORKER_LEASE_SEC", "30") or 30),
        "poll_ms": int(os.getenv("WORKER_POLL_MS", "0") or 0),
        "drain": (os.getenv("WORKER_DRAIN") or "").strip().lower() in {"1", "true", "yes", "on"},
        "max_jobs": (os.getenv("WORKER_MAX_JOBS") or "").strip() or None,
    }
    try:
        meta_json = json.dumps(meta, ensure_ascii=False)
    except Exception:
        meta_json = None

    conn.execute(
        """
        INSERT INTO worker_heartbeats(worker_id, last_seen_ts, pid, hostname, version, meta_json)
        VALUES (?, ?, ?, ?, ?, ?)
        ON CONFLICT(worker_id) DO UPDATE SET
          last_seen_ts=excluded.last_seen_ts,
          pid=excluded.pid,
          hostname=excluded.hostname,
          version=excluded.version,
          meta_json=excluded.meta_json
        """,
        (str(worker_id), str(now_iso), pid, host, version, meta_json),
    )


def renew_lease(conn, *, run_id: str, worker_id: str) -> None:
    """Touch locked_ts for a running job to prevent stale reclaim while alive."""
    now_iso = _utc_now_iso_seconds()
    conn.execute(
        """
        UPDATE job_queue
        SET locked_ts=?
        WHERE run_id=? AND status='running' AND locked_by=?
        """,
        (now_iso, str(run_id), str(worker_id)),
    )


def _lease_renewer(*, run_id: str, worker_id: str, lease_seconds: int, stop: threading.Event) -> None:
    tick = min(10, max(1, int(int(lease_seconds or 30) // 3)))
    while not stop.wait(float(tick)):
        try:
            with db() as conn:
                ensure_db_schema(conn)
                _ensure_job_queue_table(conn)
                renew_lease(conn, run_id=run_id, worker_id=worker_id)
                conn.commit()
        except Exception as e:
            log.warning("lease.renew_failed run_id=%s worker_id=%s err=%s", str(run_id), str(worker_id), str(e))


# -------------------------
# job_queue schema (keep consistent with api_server)
# -------------------------
def _ensure_job_queue_table(conn) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS job_queue (
          job_id TEXT PRIMARY KEY,
          run_id TEXT NOT NULL,
          status TEXT NOT NULL,
          idempotency_key TEXT UNIQUE,
          payload_json TEXT NOT NULL,
          created_ts TEXT NOT NULL,
          started_ts TEXT,
          finished_ts TEXT,
          locked_by TEXT,
          locked_ts TEXT,
          lock_token TEXT,
          cancel_requested INTEGER NOT NULL DEFAULT 0,
          last_error TEXT
        );
        """
    )
    conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_job_queue_status_locked
        ON job_queue(status, locked_ts);
        """
    )
    conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_job_queue_run
        ON job_queue(run_id);
        """
    )
    try:
        conn.execute(
            """
            CREATE UNIQUE INDEX IF NOT EXISTS uq_job_queue_idempotency_key
            ON job_queue(idempotency_key)
            WHERE idempotency_key IS NOT NULL AND idempotency_key != '';
            """
        )
    except Exception:
        pass


@dataclass
class ClaimedJob:
    job_id: str
    run_id: str
    payload: Dict[str, Any]
    locked_by: str
    locked_ts: str
    lease_seconds: int = 30
    lock_token: str = ""


# -------------------------
# Queue helpers
# -------------------------
def _cancel_requested(conn, run_id: str) -> bool:
    row = conn.execute("SELECT cancel_requested FROM job_queue WHERE run_id = ? LIMIT 1", (run_id,)).fetchone()
    return bool(row and int(row[0] or 0) == 1)


def _mark_queue_status(
    conn,
    *,
    job_id: str,
    status: str,
    finished_ts: Optional[str] = None,
    last_error: Optional[str] = None,
    run_id: Optional[str] = None,
    locked_by: Optional[str] = None,
    lock_token: Optional[str] = None,
) -> None:
    fence = bool(run_id and locked_by and lock_token)
    if fence:
        if finished_ts:
            conn.execute(
                """
                UPDATE job_queue
                SET status=?, finished_ts=?, last_error=?
                WHERE job_id=? AND run_id=? AND status='running' AND locked_by=? AND lock_token=?
                """,
                (status, finished_ts, last_error, job_id, str(run_id), str(locked_by), str(lock_token)),
            )
        else:
            conn.execute(
                """
                UPDATE job_queue
                SET status=?, last_error=?
                WHERE job_id=? AND run_id=? AND status='running' AND locked_by=? AND lock_token=?
                """,
                (status, last_error, job_id, str(run_id), str(locked_by), str(lock_token)),
            )
        return

    if finished_ts:
        conn.execute(
            "UPDATE job_queue SET status=?, finished_ts=?, last_error=? WHERE job_id=?",
            (status, finished_ts, last_error, job_id),
        )
    else:
        conn.execute(
            "UPDATE job_queue SET status=?, last_error=? WHERE job_id=?",
            (status, last_error, job_id),
        )


def _mark_canceled(conn, *, job_id: str, run_id: str, finished_ts: str, locked_by: str, lock_token: str) -> None:
    from . import api_server as api

    _mark_queue_status(
        conn,
        job_id=job_id,
        status="canceled",
        finished_ts=finished_ts,
        last_error=None,
        run_id=run_id,
        locked_by=locked_by,
        lock_token=lock_token,
    )

    # Update agent_runs snapshot to canceled (preserve prompt/cwd if present)
    run = api.get_run(conn, run_id) or {}
    snap = dict(run)
    snap["run_id"] = run_id
    snap["created_ts"] = str(run.get("created_ts") or finished_ts)
    snap["status"] = api.STATUS_CANCELED
    api._save_run(conn, snap)


def _reclaim_stale_leases(conn, *, lease_seconds: int, now_iso: str, worker_id: str) -> int:
    """Reclaim jobs stuck in running due to a dead worker (expired lease)."""
    def _parse_iso_dt(s: str) -> Optional[datetime]:
        ss = (s or "").strip()
        if not ss:
            return None
        try:
            # worker uses "%Y-%m-%d %H:%M:%S" for locked_ts/now_iso
            if ("T" not in ss) and ("+" not in ss) and ("Z" not in ss):
                return datetime.strptime(ss, "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
            if ss.endswith("Z"):
                ss = ss[:-1] + "+00:00"
            dt = datetime.fromisoformat(ss)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt
        except Exception:
            return None

    now_dt = _parse_iso_dt(str(now_iso))
    if now_dt is None:
        log.warning("job.reclaimed.parse_failed now_iso=%s worker_id=%s", str(now_iso), str(worker_id))
        return 0

    lease_seconds = int(lease_seconds or 30)
    rows = conn.execute(
        """
        SELECT job_id, locked_ts
        FROM job_queue
        WHERE status='running' AND locked_ts IS NOT NULL
        """
    ).fetchall()

    stale_job_ids: list[str] = []
    for job_id, locked_ts in (rows or []):
        ldt = _parse_iso_dt(str(locked_ts or ""))
        if ldt is None:
            log.warning("job.reclaimed.parse_failed locked_ts=%s job_id=%s worker_id=%s", str(locked_ts or ""), str(job_id), str(worker_id))
            continue
        age_s = (now_dt - ldt).total_seconds()
        if age_s > float(lease_seconds):
            stale_job_ids.append(str(job_id))

    if not stale_job_ids:
        return 0

    placeholders = ",".join(["?"] * len(stale_job_ids))
    cur = conn.execute(
        f"""
        UPDATE job_queue
        SET status='queued', locked_by=NULL, locked_ts=NULL, lock_token=NULL, last_error=NULL
        WHERE job_id IN ({placeholders})
        """,
        tuple(stale_job_ids),
    )

    reclaimed = int(cur.rowcount or 0)
    if reclaimed > 0:
        log.warning("job.reclaimed count=%s worker_id=%s", reclaimed, worker_id)
    return reclaimed


def claim_one(
    *,
    lease_seconds: int = 30,
    locked_by: Optional[str] = None,
    run_id: Optional[str] = None,
    conn=None,
) -> Optional[ClaimedJob]:
    """
    Claim one queued job. Uses a lease by setting locked_ts.
    """
    if locked_by is None:
        locked_by = (os.getenv("SPARK_WORKER_ID") or "worker").strip() or "worker"

    now_iso = _utc_now_iso_seconds()
    expired_iso = _utc_minus_seconds_iso_seconds(int(lease_seconds or 30))

    def _claim_in_conn(conn) -> Optional[ClaimedJob]:
        ensure_db_schema(conn)
        _ensure_job_queue_table(conn)

        # Optional global running throttle.
        try:
            max_running = int(os.getenv("SPARK_MAX_RUNNING_JOBS", "0") or 0)
        except Exception:
            max_running = 0

        if max_running > 0:
            try:
                row = conn.execute("SELECT COUNT(*) FROM job_queue WHERE status='running'").fetchone()
                running_n = int((row[0] if row else 0) or 0)
                if running_n >= max_running:
                    return None
            except Exception:
                pass

        # Must-have: reclaim stale running jobs so they don't get stuck forever.
        _reclaim_stale_leases(conn, lease_seconds=int(lease_seconds or 30), now_iso=now_iso, worker_id=str(locked_by))
        conn.commit()

        if run_id:
            # When targeting a specific run_id, allow recovering a stale running
            # job even if its status is still 'running' (e.g. previous worker died).
            row = conn.execute(
                """
                SELECT job_id, run_id, payload_json, status, locked_ts
                FROM job_queue
                WHERE run_id = ?
                  AND (
                        status = 'queued'
                        OR (
                            status = 'running'
                            AND locked_ts IS NOT NULL
                            AND locked_ts < ?
                        )
                  )
                LIMIT 1
                """,
                (run_id, expired_iso),
            ).fetchone()
        else:
            row = conn.execute(
                """
                SELECT job_id, run_id, payload_json
                FROM job_queue
                WHERE status = 'queued'
                ORDER BY created_ts ASC
                LIMIT 1
                """,
            ).fetchone()

        if not row:
            return None

        if run_id:
            job_id, rid, payload_json, prev_status, prev_locked_ts = row
        else:
            job_id, rid, payload_json = row

        lock_token = uuid.uuid4().hex

        if run_id:
            cur = conn.execute(
                """
                UPDATE job_queue
                SET locked_by=?, locked_ts=?, status='running', started_ts=COALESCE(started_ts, ?), lock_token=?
                WHERE job_id=?
                  AND (
                        status='queued'
                        OR (
                            status='running'
                            AND locked_ts IS NOT NULL
                            AND locked_ts < ?
                        )
                  )
                """,
                (locked_by, now_iso, now_iso, lock_token, job_id, expired_iso),
            )
        else:
            cur = conn.execute(
                """
                UPDATE job_queue
                SET locked_by=?, locked_ts=?, status='running', started_ts=COALESCE(started_ts, ?), lock_token=?
                WHERE job_id=? AND status='queued'
                """,
                (locked_by, now_iso, now_iso, lock_token, job_id),
            )

        if cur.rowcount == 0:
            return None  # race

        try:
            payload = json.loads(payload_json or "{}")
            if not isinstance(payload, dict):
                payload = {}
        except Exception:
            payload = {}

        conn.commit()
        log.info("job.claimed job_id=%s run_id=%s worker_id=%s", str(job_id), str(rid), str(locked_by))
        return ClaimedJob(
            job_id=str(job_id),
            run_id=str(rid),
            payload=payload,
            locked_by=locked_by,
            locked_ts=now_iso,
            lease_seconds=int(lease_seconds or 30),
            lock_token=str(lock_token),
        )

    if conn is not None:
        return _claim_in_conn(conn)

    with db() as conn2:
        return _claim_in_conn(conn2)


# -------------------------
# Execution (the important part)
# -------------------------
def _has_needed_grants(api, conn, *, needs: Dict[str, bool]) -> List[str]:
    caps = api._needs_to_caps(needs)
    now_iso = api._utc_now_iso()
    granted = {cap: api._has_grant_for_cap(conn, cap, now_iso) for cap in caps}
    missing = [cap for cap in caps if not granted.get(cap, False)]
    return missing


def _build_attempt_row(
    *,
    api,
    run_id: str,
    attempt: int,
    candidate: int,
    candidate_attempt: int,
    status: str,
    cwd: str,
    prompt: str,
    code: str,
    warnings: List[str],
    approvals: Dict[str, bool],
    stdout: str,
    stderr: str,
    error: str,
) -> Dict[str, Any]:
    row = {
        "run_id": run_id,
        "created_ts": api._now(),
        "status": status,
        "attempt": int(attempt),
        "cwd": cwd or "",
        "prompt": prompt or "",
        "code": code or "",
        "warnings": json.dumps(warnings or []),
        "approvals": json.dumps(approvals or {}),
        "stdout": stdout or "",
        "stderr": stderr or "",
        "error": error or "",
        "candidate": int(candidate),
        "candidate_attempt": int(candidate_attempt),
        "candidate_score": 0,
        "outcome_reason": "{}",
    }
    api._validate_row_invariants(row)
    return row


def _execute_single_candidate_job(api, conn, *, run_id: str, prompt: str, cwd: str) -> Dict[str, Any]:
    """
    candidates == 1 path: retries until success/needs/blocked/max_retries.
    Persists attempts via api._persist (updates agent_runs snapshot too).
    """
    max_tries = int(getattr(api.STATE.agent_policy, "max_retries", 5) or 5)
    max_tries = max(1, max_tries)

    prev_code: Optional[str] = None
    last_error_for_codegen: Optional[str] = None

    final_row: Optional[Dict[str, Any]] = None

    for attempt in range(1, max_tries + 1):
        # cancellation check (between retry iterations)
        if _cancel_requested(conn, run_id):
            row = _build_attempt_row(
                api=api,
                run_id=run_id,
                attempt=attempt,
                candidate=1,
                candidate_attempt=1,
                status=api.STATUS_CANCELED,
                cwd=cwd,
                prompt=prompt,
                code="",
                warnings=[],
                approvals={},
                stdout="",
                stderr="",
                error="CANCEL_REQUESTED",
            )
            row["candidate_score"] = api._score_candidate(row, [])
            row["outcome_reason"] = json.dumps(api._outcome_reason(row, []), ensure_ascii=False)
            api._validate_row_invariants(row)
            api._persist(conn, row)
            final_row = row
            break

        # ---- memory context injection (tests expect this)
        mem_ctx, _tel = api._memory_recall_context_with_telemetry(prompt, top_k=8, max_chars=1200)
        plans = api._candidate_plan(prompt, mem_ctx, candidates_n=1)
        eff_prompt = plans[0]["effective_prompt"] if plans else prompt

        code = api.STATE.codegen.generate_code(eff_prompt, error=last_error_for_codegen, previous_code=prev_code)
        prev_code = code

        warnings = api.risk_scan(code)
        needs_full = api.classify_warnings(warnings)

        if needs_full.get("policy_block"):
            row = _build_attempt_row(
                api=api,
                run_id=run_id,
                attempt=attempt,
                candidate=1,
                candidate_attempt=1,
                status=api.STATUS_BLOCKED,
                cwd=cwd,
                prompt=prompt,
                code=code,
                warnings=warnings,
                approvals={},
                stdout="",
                stderr="",
                error="POLICY_VIOLATION",
            )
            row["candidate_score"] = api._score_candidate(row, warnings)
            row["outcome_reason"] = json.dumps(api._outcome_reason(row, warnings), ensure_ascii=False)
            api._validate_row_invariants(row)
            api._persist(conn, row)
            final_row = row
            break

        needs = api._approvable_needs(needs_full)
        missing = _has_needed_grants(api, conn, needs=needs)

        if missing:
            row = _build_attempt_row(
                api=api,
                run_id=run_id,
                attempt=attempt,
                candidate=1,
                candidate_attempt=1,
                status=api.STATUS_NEEDS,
                cwd=cwd,
                prompt=prompt,
                code=code,
                warnings=warnings,
                approvals={},
                stdout="",
                stderr="",
                error="Pending approval required",
            )
            row["candidate_score"] = api._score_candidate(row, warnings)
            row["outcome_reason"] = json.dumps(api._outcome_reason(row, warnings), ensure_ascii=False)
            api._validate_row_invariants(row)
            api._persist(conn, row)
            final_row = row
            break

        approvals = api._approvals_from_needs(needs)
        if not api.policy_allows(api.STATE.agent_policy, needs, approvals):
            row = _build_attempt_row(
                api=api,
                run_id=run_id,
                attempt=attempt,
                candidate=1,
                candidate_attempt=1,
                status=api.STATUS_NEEDS,
                cwd=cwd,
                prompt=prompt,
                code=code,
                warnings=warnings,
                approvals=approvals,
                stdout="",
                stderr="",
                error="Core policy denies requested capabilities",
            )
            row["candidate_score"] = api._score_candidate(row, warnings)
            row["outcome_reason"] = json.dumps(api._outcome_reason(row, warnings), ensure_ascii=False)
            api._validate_row_invariants(row)
            api._persist(conn, row)
            final_row = row
            break

        allow_imports = api._allow_imports_from_approvals(approvals)

        # cancellation check (right before execute_python)
        if _cancel_requested(conn, run_id):
            row = _build_attempt_row(
                api=api,
                run_id=run_id,
                attempt=attempt,
                candidate=1,
                candidate_attempt=1,
                status=api.STATUS_CANCELED,
                cwd=cwd,
                prompt=prompt,
                code=code,
                warnings=warnings,
                approvals=approvals,
                stdout="",
                stderr="",
                error="CANCEL_REQUESTED",
            )
            row["candidate_score"] = api._score_candidate(row, warnings)
            row["outcome_reason"] = json.dumps(api._outcome_reason(row, warnings), ensure_ascii=False)
            api._validate_row_invariants(row)
            api._persist(conn, row)
            final_row = row
            break

        stop = threading.Event()
        t = threading.Thread(
            target=_lease_renewer,
            kwargs={
                "run_id": run_id,
                "worker_id": str(os.getenv("SPARK_WORKER_ID") or "worker"),
                "lease_seconds": int(os.getenv("SPARK_WORKER_LEASE_SEC", "30") or 30),
                "stop": stop,
            },
            daemon=True,
        )
        t.start()
        try:
            stdout, stderr, err = api.execute_python(
                api.STATE.agent_policy,
                run_id,
                code,
                allow_imports=allow_imports,
                cwd=(cwd or None),
            )
        finally:
            stop.set()
            try:
                t.join(timeout=1.0)
            except Exception:
                pass

        # normalize outcome similar to api_server endpoints
        if err == "POLICY_VIOLATION":
            status = api.STATUS_BLOCKED
            error = "POLICY_VIOLATION"
        elif api._no_stdout(stdout) and not err:
            status = api.STATUS_FAILED
            error = "EMPTY_OUTPUT: code ran but produced no output"
        elif (not err) and (stderr and stderr.strip()):
            status = api.STATUS_FAILED
            error = f"STDERR_OUTPUT: {stderr.strip()}"
        elif err:
            status = api.STATUS_FAILED
            error = (err or "").strip() or "UNKNOWN_ERROR"
        else:
            status = api.STATUS_SUCCESS
            error = ""

        row = _build_attempt_row(
            api=api,
            run_id=run_id,
            attempt=attempt,
            candidate=1,
            candidate_attempt=1,
            status=status,
            cwd=cwd,
            prompt=prompt,
            code=code,
            warnings=warnings,
            approvals=approvals,
            stdout=stdout,
            stderr=stderr,
            error=error,
        )
        row["candidate_score"] = api._score_candidate(row, warnings)
        row["outcome_reason"] = json.dumps(api._outcome_reason(row, warnings), ensure_ascii=False)
        api._validate_row_invariants(row)
        api._persist(conn, row)

        final_row = row

        if status == api.STATUS_SUCCESS or status in {api.STATUS_NEEDS, api.STATUS_BLOCKED}:
            break

        # failed -> retry
        last_error_for_codegen = error

    # finalize (ranks, sets winner fields, auto-learn)
    if final_row:
        try:
            api._finalize_run(run_id, winner_row=final_row, all_rows=None)
        except Exception:
            pass

    return final_row or {"status": api.STATUS_FAILED, "error": "worker_failed"}


def _execute_multi_candidate_job(api, conn, *, run_id: str, prompt: str, cwd: str, candidates: int) -> Dict[str, Any]:
    """
    candidates > 1 path: one attempt per candidate (tests expect that).

    FIX 1: Each candidate gets a globally unique attempt number (offset + idx),
            matching what _execute_agent_run_for_worker does.  This prevents
            UNIQUE constraint violations on the (run_id, attempt, candidate,
            candidate_attempt) primary key.

    FIX 2: LLM code generation for all candidates runs in parallel via
            ThreadPoolExecutor so N candidates take ~1× LLM latency, not N×.
    """
    import concurrent.futures

    candidates = max(1, int(candidates or 1))
    all_rows: List[Dict[str, Any]] = []

    # Build memory context once (shared across candidates)
    mem_ctx, _tel = api._memory_recall_context_with_telemetry(prompt, top_k=8, max_chars=1200)
    plans = api._candidate_plan(prompt, mem_ctx, candidates_n=candidates)

    # Determine the attempt offset so each candidate gets a unique attempt number.
    # This is the key fix: instead of attempt=1 for every candidate, we use
    # attempt = attempt_offset + candidate_index (1-based).
    try:
        with db() as _tmp_conn:
            from .services.agent_runner import ensure_db_schema as _edb
            _edb(_tmp_conn)
            cur = _tmp_conn.execute(
                "SELECT COALESCE(MAX(attempt), 0) FROM agent_attempts WHERE run_id = ?", (run_id,)
            )
            attempt_offset = int((cur.fetchone() or [0])[0])
    except Exception:
        attempt_offset = 0

    # -----------------------------------------------------------------
    # Phase 1: parallel LLM code generation for all candidates at once.
    # -----------------------------------------------------------------
    def _generate_for_candidate(idx: int) -> tuple:
        """Returns (idx, eff_prompt, code) – runs in a thread."""
        eff_prompt = plans[idx - 1]["effective_prompt"] if (idx - 1) < len(plans) else prompt
        code = api.STATE.codegen.generate_code(eff_prompt, error=None, previous_code=None)
        return idx, eff_prompt, code

    # Bail out early if already cancelled before we start generating.
    if _cancel_requested(conn, run_id):
        row = _build_attempt_row(
            api=api, run_id=run_id, attempt=attempt_offset + 1, candidate=1,
            candidate_attempt=1, status=api.STATUS_CANCELED, cwd=cwd, prompt=prompt,
            code="", warnings=[], approvals={}, stdout="", stderr="", error="CANCEL_REQUESTED",
        )
        row["candidate_score"] = api._score_candidate(row, [])
        row["outcome_reason"] = json.dumps(api._outcome_reason(row, []), ensure_ascii=False)
        api._validate_row_invariants(row)
        api._persist_attempt_only(conn, row)
        return row

    generated: Dict[int, tuple] = {}  # idx -> (eff_prompt, code)
    with concurrent.futures.ThreadPoolExecutor(max_workers=candidates) as pool:
        futures = {pool.submit(_generate_for_candidate, idx): idx for idx in range(1, candidates + 1)}
        for fut in concurrent.futures.as_completed(futures):
            try:
                idx, _eff, code = fut.result()
                generated[idx] = (_eff, code)
            except Exception as exc:
                idx = futures[fut]
                # On generation failure treat as a failed row so we still have a result.
                generated[idx] = (prompt, f"# codegen error: {exc}\nprint('codegen_error')")

    # -----------------------------------------------------------------
    # Phase 2: risk scan + execute each candidate serially (DB + sandbox).
    # -----------------------------------------------------------------
    for idx in range(1, candidates + 1):
        attempt = attempt_offset + idx  # unique per candidate

        # cancellation check between candidates
        if _cancel_requested(conn, run_id):
            row = _build_attempt_row(
                api=api, run_id=run_id, attempt=attempt, candidate=idx,
                candidate_attempt=1, status=api.STATUS_CANCELED, cwd=cwd, prompt=prompt,
                code="", warnings=[], approvals={}, stdout="", stderr="", error="CANCEL_REQUESTED",
            )
            row["candidate_score"] = api._score_candidate(row, [])
            row["outcome_reason"] = json.dumps(api._outcome_reason(row, []), ensure_ascii=False)
            api._validate_row_invariants(row)
            api._persist_attempt_only(conn, row)
            all_rows.append(row)
            break

        _eff_prompt, code = generated.get(idx, (prompt, "print('no_code')"))

        warnings = api.risk_scan(code)
        needs_full = api.classify_warnings(warnings)

        if needs_full.get("policy_block"):
            row = _build_attempt_row(
                api=api, run_id=run_id, attempt=attempt, candidate=idx,
                candidate_attempt=1, status=api.STATUS_BLOCKED, cwd=cwd, prompt=prompt,
                code=code, warnings=warnings, approvals={}, stdout="", stderr="",
                error="POLICY_VIOLATION",
            )
            row["candidate_score"] = api._score_candidate(row, warnings)
            row["outcome_reason"] = json.dumps(api._outcome_reason(row, warnings), ensure_ascii=False)
            api._validate_row_invariants(row)
            api._persist_attempt_only(conn, row)
            all_rows.append(row)
            continue

        needs = api._approvable_needs(needs_full)
        missing = _has_needed_grants(api, conn, needs=needs)

        if missing:
            row = _build_attempt_row(
                api=api, run_id=run_id, attempt=attempt, candidate=idx,
                candidate_attempt=1, status=api.STATUS_NEEDS, cwd=cwd, prompt=prompt,
                code=code, warnings=warnings, approvals={}, stdout="", stderr="",
                error="Pending approval required",
            )
            row["candidate_score"] = api._score_candidate(row, warnings)
            row["outcome_reason"] = json.dumps(api._outcome_reason(row, warnings), ensure_ascii=False)
            api._validate_row_invariants(row)
            api._persist_attempt_only(conn, row)
            all_rows.append(row)
            continue

        approvals = api._approvals_from_needs(needs)
        if not api.policy_allows(api.STATE.agent_policy, needs, approvals):
            row = _build_attempt_row(
                api=api, run_id=run_id, attempt=attempt, candidate=idx,
                candidate_attempt=1, status=api.STATUS_NEEDS, cwd=cwd, prompt=prompt,
                code=code, warnings=warnings, approvals=approvals, stdout="", stderr="",
                error="Core policy denies requested capabilities",
            )
            row["candidate_score"] = api._score_candidate(row, warnings)
            row["outcome_reason"] = json.dumps(api._outcome_reason(row, warnings), ensure_ascii=False)
            api._validate_row_invariants(row)
            api._persist_attempt_only(conn, row)
            all_rows.append(row)
            continue

        allow_imports = api._allow_imports_from_approvals(approvals)

        # cancellation check right before execution
        if _cancel_requested(conn, run_id):
            row = _build_attempt_row(
                api=api, run_id=run_id, attempt=attempt, candidate=idx,
                candidate_attempt=1, status=api.STATUS_CANCELED, cwd=cwd, prompt=prompt,
                code=code, warnings=warnings, approvals=approvals, stdout="", stderr="",
                error="CANCEL_REQUESTED",
            )
            row["candidate_score"] = api._score_candidate(row, warnings)
            row["outcome_reason"] = json.dumps(api._outcome_reason(row, warnings), ensure_ascii=False)
            api._validate_row_invariants(row)
            api._persist_attempt_only(conn, row)
            all_rows.append(row)
            break

        stdout, stderr, err = api.execute_python(
            api.STATE.agent_policy, run_id, code,
            allow_imports=allow_imports, cwd=(cwd or None),
        )

        if err == "POLICY_VIOLATION":
            status = api.STATUS_BLOCKED
            error = "POLICY_VIOLATION"
        elif api._no_stdout(stdout) and not err:
            status = api.STATUS_FAILED
            error = "EMPTY_OUTPUT: code ran but produced no output"
        elif (not err) and (stderr and stderr.strip()):
            status = api.STATUS_FAILED
            error = f"STDERR_OUTPUT: {stderr.strip()}"
        elif err:
            status = api.STATUS_FAILED
            error = (err or "").strip() or "UNKNOWN_ERROR"
        else:
            status = api.STATUS_SUCCESS
            error = ""

        row = _build_attempt_row(
            api=api, run_id=run_id, attempt=attempt, candidate=idx,
            candidate_attempt=1, status=status, cwd=cwd, prompt=prompt,
            code=code, warnings=warnings, approvals=approvals,
            stdout=stdout, stderr=stderr, error=error,
        )
        row["candidate_score"] = api._score_candidate(row, warnings)
        row["outcome_reason"] = json.dumps(api._outcome_reason(row, warnings), ensure_ascii=False)
        api._validate_row_invariants(row)
        api._persist_attempt_only(conn, row)
        all_rows.append(row)

    # -----------------------------------------------------------------
    # Winner selection + run finalization
    # -----------------------------------------------------------------
    winner = None
    try:
        winner = api.get_winner_attempt(conn, run_id)
    except Exception:
        winner = None

    if not winner and all_rows:
        winner = sorted(
            all_rows,
            key=lambda r: (
                -int(r.get("candidate_score") or 0),
                0 if (r.get("status") == api.STATUS_SUCCESS) else 1,
                int(r.get("attempt") or 1),
                int(r.get("candidate") or 1),
                int(r.get("candidate_attempt") or 1),
            ),
        )[0]

    if winner:
        try:
            api._finalize_run(run_id, winner_row=winner, all_rows=all_rows)
        except Exception:
            pass

    return winner or {"status": api.STATUS_FAILED, "error": "no_candidates"}


def _process_claimed(job: ClaimedJob) -> Optional[str]:
    from . import api_server as api

    run_id = job.run_id
    job_id = job.job_id
    finished_ts = _utc_now_iso_seconds()

    # ensure api_server state is usable (tests/import reloads)
    try:
        from .config import load_settings
        load_settings()
        api._ensure_state_initialized()
    except Exception:
        pass

    with db() as conn:
        ensure_db_schema(conn)
        _ensure_job_queue_table(conn)

        # Renew lease at start of processing.
        try:
            renew_lease(conn, run_id=run_id, worker_id=str(job.locked_by))
            conn.commit()
        except Exception:
            pass

        log.info("job.started job_id=%s run_id=%s worker_id=%s", str(job_id), str(run_id), str(job.locked_by))

        if _cancel_requested(conn, run_id):
            _mark_queue_status(
                conn,
                job_id=job_id,
                status="canceled",
                finished_ts=finished_ts,
                last_error=None,
                run_id=run_id,
                locked_by=job.locked_by,
                lock_token=job.lock_token,
            )

            from . import api_server as api

            run = api.get_run(conn, run_id) or {}
            snap = dict(run)
            snap["run_id"] = run_id
            snap["created_ts"] = str(run.get("created_ts") or finished_ts)
            snap["status"] = api.STATUS_CANCELED
            api._save_run(conn, snap)
            conn.commit()
            log.info("job.finished job_id=%s run_id=%s status=canceled worker_id=%s", str(job_id), str(run_id), str(job.locked_by))
            return run_id

        # read run snapshot (prompt/cwd live there)
        run = api.get_run(conn, run_id) or {}
        prompt = str(run.get("prompt") or job.payload.get("prompt") or "")
        cwd = str(run.get("cwd") or job.payload.get("cwd") or "")
        candidates = int(job.payload.get("candidates") or 1)

        try:
            if candidates <= 1:
                try:
                    renew_lease(conn, run_id=run_id, worker_id=str(job.locked_by))
                    conn.commit()
                except Exception:
                    pass
                result = _execute_single_candidate_job(api, conn, run_id=run_id, prompt=prompt, cwd=cwd)
            else:
                try:
                    renew_lease(conn, run_id=run_id, worker_id=str(job.locked_by))
                    conn.commit()
                except Exception:
                    pass
                result = _execute_multi_candidate_job(api, conn, run_id=run_id, prompt=prompt, cwd=cwd, candidates=candidates)

            status = str(result.get("status") or "").strip() or api.STATUS_FAILED
            err = str(result.get("error") or "")

            # map run status -> queue status
            if status == api.STATUS_SUCCESS:
                q_status = Q_DONE
                last_error = None
            elif status == api.STATUS_FAILED:
                q_status = Q_FAILED
                last_error = err or None
            elif status == api.STATUS_CANCELED:
                q_status = Q_CANCELED
                last_error = None
            elif status == api.STATUS_NEEDS:
                q_status = Q_NEEDS
                last_error = None
            elif status == api.STATUS_BLOCKED:
                q_status = Q_BLOCKED
                last_error = None
            else:
                q_status = Q_FAILED
                last_error = f"unknown_terminal_status:{status}" if status else "unknown_terminal_status:"

            _mark_queue_status(
                conn,
                job_id=job_id,
                status=q_status,
                finished_ts=finished_ts,
                last_error=last_error,
                run_id=run_id,
                locked_by=job.locked_by,
                lock_token=job.lock_token,
            )
            conn.commit()
            log.info("job.finished job_id=%s run_id=%s status=%s worker_id=%s", str(job_id), str(run_id), str(q_status), str(job.locked_by))
            return run_id

        except Exception as e:
            _mark_queue_status(
                conn,
                job_id=job_id,
                status=Q_FAILED,
                finished_ts=finished_ts,
                last_error=str(e),
                run_id=run_id,
                locked_by=job.locked_by,
                lock_token=job.lock_token,
            )
            # FIX: also update agent_runs so the UI doesn't keep showing "queued".
            # When _execute_multi_candidate_job throws (e.g. UNIQUE constraint), the
            # agent_runs row is never updated from its initial "queued" state.
            try:
                run_snap = api.get_run(conn, run_id) or {}
                snap = dict(run_snap)
                snap["run_id"] = run_id
                snap["created_ts"] = str(run_snap.get("created_ts") or finished_ts)
                snap["status"] = api.STATUS_FAILED
                snap["error"] = str(e)
                api._save_run(conn, snap)
            except Exception:
                pass
            conn.commit()
            log.error("job.failed job_id=%s run_id=%s worker_id=%s err=%s", str(job_id), str(run_id), str(job.locked_by), str(e))
            return run_id


# -------------------------
# Public helpers used by tests
# -------------------------
def process_one(*, lease_seconds: int = 30) -> Optional[str]:
    job = claim_one(lease_seconds=lease_seconds)
    if not job:
        return None
    return _process_claimed(job)


def process_run_id(run_id: str, *, lease_seconds: int = 30) -> Optional[str]:
    job = claim_one(lease_seconds=lease_seconds, run_id=run_id)
    if not job:
        return None
    return _process_claimed(job)


# -------------------------
# Worker loop + CLI
# -------------------------
def run_worker(*, single_job: bool = False, run_id: Optional[str] = None, poll_interval: int = 2) -> None:
    worker_id = (os.getenv("SPARK_WORKER_ID") or "worker").strip() or "worker"
    lease_seconds = int(os.getenv("SPARK_WORKER_LEASE_SEC", "30") or 30)

    drain_mode = (os.getenv("WORKER_DRAIN") or "").strip().lower() in {"1", "true", "yes", "on"}
    max_jobs_env = (os.getenv("WORKER_MAX_JOBS") or "").strip()
    max_jobs = None
    if max_jobs_env:
        try:
            max_jobs = max(0, int(max_jobs_env))
        except Exception:
            max_jobs = None
    processed = 0
    drain_idle_loops = 0

    hb_s = int(os.getenv("WORKER_HEARTBEAT_SECONDS", "5") or 5)
    last_hb = 0.0
    idle_streak = 0

    poll_ms_env = (os.getenv("WORKER_POLL_MS") or "").strip()
    poll_ms = None
    if poll_ms_env:
        try:
            poll_ms = max(0, int(poll_ms_env))
        except Exception:
            poll_ms = None

    base_sleep = max(0.05, float((poll_ms or (int(poll_interval or 2) * 1000)) / 1000.0))
    max_sleep = 2.0

    log.info("worker.start id=%s lease=%ss db=%s drain=%s max_jobs=%s", worker_id, lease_seconds, _db_path(), bool(drain_mode), (max_jobs if max_jobs is not None else ""))

    shutdown_requested = False

    def _handle_shutdown(signum, frame):
        nonlocal shutdown_requested
        shutdown_requested = True
        log.info("worker.shutdown signal=%s", signum)

    signal.signal(signal.SIGINT, _handle_shutdown)
    signal.signal(signal.SIGTERM, _handle_shutdown)

    while not shutdown_requested:
        # Heartbeat tick (must run even when idle)
        try:
            now_m = time.monotonic()
            if (now_m - last_hb) >= float(max(1, hb_s)):
                with db() as conn:
                    ensure_db_schema(conn)
                    _heartbeat_upsert(conn, worker_id=str(worker_id))
                    conn.commit()
                last_hb = now_m
        except Exception:
            pass

        if drain_mode and (not run_id):
            # Drain mode: do not claim new work.
            rid = None
            drain_idle_loops += 1
        else:
            rid = process_run_id(run_id, lease_seconds=lease_seconds) if run_id else process_one(lease_seconds=lease_seconds)

        if rid:
            log.info("worker.processed run_id=%s", rid)
            idle_streak = 0
            processed += 1
            drain_idle_loops = 0
            if single_job or run_id:
                break
            if max_jobs is not None and processed >= int(max_jobs):
                log.info("worker.max_jobs_exit processed=%s", processed)
                break
            continue

        if single_job or run_id:
            break

        if drain_mode and (not run_id):
            # In drain mode, we exit once we've observed at least one idle loop
            # (i.e., no in-flight job in this process).
            if drain_idle_loops >= 1:
                log.info("worker.drain idle_exit")
                break

        idle_streak += 1
        sleep_s = min(max_sleep, base_sleep * (1.2 ** float(idle_streak)))
        sleep_s *= random.uniform(0.8, 1.2)
        time.sleep(max(0.0, float(sleep_s)))

    log.info("worker.stop")


def main():
    parser = argparse.ArgumentParser(description="Spark worker process")
    parser.add_argument("--single-job", action="store_true", help="Process one job then exit")
    parser.add_argument("--run-id", default=None, help="Process a specific run_id then exit")
    parser.add_argument("--poll-interval", type=int, default=2, help="Polling interval seconds")
    parser.add_argument("--lease-seconds", type=int, default=None, help="Lease seconds (overrides env)")
    parser.add_argument("--verbose", "-v", action="store_true", help="Verbose logging")
    args = parser.parse_args()

    _configure_logging(verbose=bool(args.verbose))

    if args.lease_seconds is not None:
        os.environ["SPARK_WORKER_LEASE_SEC"] = str(int(args.lease_seconds))

    run_worker(single_job=bool(args.single_job), run_id=(args.run_id or None), poll_interval=int(args.poll_interval or 2))


if __name__ == "__main__":
    main()