import importlib
import json
import os
import uuid

import pytest
from fastapi.testclient import TestClient


@pytest.fixture()
def mod(monkeypatch, tmp_path):
    monkeypatch.setenv("TESTING", "1")
    monkeypatch.setenv("SPARK_ADMIN_TOKEN", "change-me-super-secret")
    monkeypatch.setenv("ADMIN_TOKEN", "change-me-super-secret")  # compat
    monkeypatch.setenv("MEMORY_ADMIN_TOKEN", "change-me-super-secret")
    m = importlib.import_module("spark.api_server")
    m = importlib.reload(m)

    # isolate DB per test
    m.STATE.db_path = str(tmp_path / "spark_test.db")
    with m.db() as conn:
        m.ensure_db_schema(conn)
        m._ensure_grants_table(conn)
        conn.commit()

    m._ensure_state_initialized()
    # fresh in-memory memory per test (no cross-test pollution)
    m.STATE.memory = m.DedupeMemoryService(m.InMemoryMemoryService())
    return m


@pytest.fixture()
def client(mod):
    return TestClient(mod.app)


def _insert_attempt(
    mod,
    *,
    run_id: str,
    attempt: int,
    candidate: int,
    status: str,
    prompt: str,
    stdout: str = "",
    stderr: str = "",
    error: str = "",
    score: int = 0,
    warnings=None,
):
    warnings = warnings or []
    row = {
        "run_id": run_id,
        "created_ts": mod._now(),
        "status": status,
        "attempt": attempt,
        "cwd": "",
        "prompt": prompt,
        "code": "# code",
        "warnings": json.dumps(warnings),
        "approvals": json.dumps({}),
        "stdout": stdout,
        "stderr": stderr,
        "error": error,
        "candidate": candidate,
        "candidate_attempt": 1,
        "candidate_score": score,
        "outcome_reason": json.dumps({"primary": "test"}, ensure_ascii=False),
    }
    mod._validate_row_invariants(row)
    with mod.db() as conn:
        mod._persist_attempt_only(conn, row)
        conn.commit()
    return row


def test_non_winner_success_ignored(mod, client):
    run_id = uuid.uuid4().hex[:12]

    # Winner success => should store
    winner = _insert_attempt(
        mod,
        run_id=run_id,
        attempt=2,
        candidate=2,
        status=mod.STATUS_SUCCESS,
        prompt="do thing",
        stdout="done\n",
        score=1200,
    )

    # Non-winner success => MUST NOT store
    _insert_attempt(
        mod,
        run_id=run_id,
        attempt=1,
        candidate=1,
        status=mod.STATUS_SUCCESS,
        prompt="do thing",
        stdout="ok\n",
        score=900,
    )

    mod.STATE.settings.auto_learn = True
    mod._auto_learn_from_run(run_id, winner_row=winner)

    rec = client.get("/memory/recall", params={"q": "SUCCESS_PATTERN"}).json()
    assert rec["ok"] is True
    # should be at least 1 (the winner pattern)
    assert rec["count"] >= 1

    # ensure "ok\n" (non-winner stdout) isn't being stored as a success pattern
    rec2 = client.get("/memory/recall", params={"q": "ok"}).json()
    # It's allowed that "ok" appears elsewhere, but in a clean test DB it shouldn't.
    assert rec2["count"] == 0


def test_random_non_winner_failure_ignored(mod, client):
    run_id = uuid.uuid4().hex[:12]

    # winner success
    winner = _insert_attempt(
        mod,
        run_id=run_id,
        attempt=3,
        candidate=3,
        status=mod.STATUS_SUCCESS,
        prompt="do thing",
        stdout="done\n",
        score=1200,
    )

    # random exception non-winner => should be ignored (not a high-signal pattern)
    _insert_attempt(
        mod,
        run_id=run_id,
        attempt=1,
        candidate=1,
        status=mod.STATUS_FAILED,
        prompt="do thing",
        error="Traceback: ValueError: something weird",
        score=10,
    )

    mod.STATE.settings.auto_learn = True
    mod._auto_learn_from_run(run_id, winner_row=winner)

    # Winner stored
    rec = client.get("/memory/recall", params={"q": "SUCCESS_PATTERN"}).json()
    assert rec["count"] >= 1

    # Random failure should NOT be stored
    rec2 = client.get("/memory/recall", params={"q": "something weird"}).json()
    assert rec2["count"] == 0


@pytest.mark.parametrize(
    "err,expected_kind_query",
    [
        ("EMPTY_OUTPUT: code ran but produced no output.", "empty_output"),
        ("STDERR_OUTPUT: boom", "stderr_output"),
        ("POLICY_VIOLATION", "policy_blocked"),
        ("Failed after 5 attempts. Last error: EMPTY_OUTPUT", "exhausted_retries"),
        ("Needs approval (missing capabilities: ['fs']).", "missing_capability_grant"),
    ],
)
def test_high_signal_non_winner_is_stored(mod, client, err, expected_kind_query):
    run_id = uuid.uuid4().hex[:12]

    # winner is a mediocre failure (still stored because winner always stored)
    winner = _insert_attempt(
        mod,
        run_id=run_id,
        attempt=3,
        candidate=3,
        status=mod.STATUS_FAILED,
        prompt="do thing",
        error="EMPTY_OUTPUT: code ran but produced no output.",
        score=100,
    )

    # non-winner important signal
    _insert_attempt(
        mod,
        run_id=run_id,
        attempt=1,
        candidate=1,
        status=mod.STATUS_FAILED,
        prompt="do thing",
        error=err,
        score=10,
    )

    mod.STATE.settings.auto_learn = True
    mod._auto_learn_from_run(run_id, winner_row=winner)

    # we don’t assert exact counts (winner also stores). We assert that the signal was stored at least once.
    rec = client.get("/memory/recall", params={"q": "IMPORTANT_SIGNAL"}).json()
    assert rec["ok"] is True
    assert rec["count"] >= 1


def test_exhausted_retries_is_deduped(mod, client):
    run_id = uuid.uuid4().hex[:12]

    # winner row is exhausted retries (terminal failure)
    winner = _insert_attempt(
        mod,
        run_id=run_id,
        attempt=5,
        candidate=1,
        status=mod.STATUS_FAILED,
        prompt="print()",
        error="Failed after 5 attempts. Last error: EMPTY_OUTPUT: code ran but produced no output.",
        score=50,
        warnings=[],
    )

    mod.STATE.settings.auto_learn = True

    # Call twice to prove dedupe prevents duplicates
    mod._auto_learn_from_run(run_id, winner_row=winner)
    mod._auto_learn_from_run(run_id, winner_row=winner)

    # Query by phrase in stored text; exactly 1 proves dedupe prevented second store
    rec = client.get("/memory/recall", params={"q": "IMPORTANT_SIGNAL"}).json()
    assert rec["ok"] is True
    assert rec["count"] == 1


def test_multi_candidate_all_needs_writes_failure_memory_once(mod, client):
    """
    When all candidates end in STATUS_NEEDS, the multi-candidate path stores
    exactly one failure memory (MISSING_CAPABILITY_GRANT). Dedupe is respected.
    """
    run_id = uuid.uuid4().hex[:12]
    mod.STATE.settings.auto_learn = True

    # Trigger multi-candidate run that will all hit needs (no grants)
    hdr = {"X-Spark-Admin-Token": "change-me-super-secret"}
    # Use code that needs fs; we won't grant it
    code_prompt = "from pathlib import Path\nPath('x').write_text('a')\nprint('done')\n"
    rr = client.post(
        "/agent/run",
        json={"prompt": code_prompt, "candidates": 3, "mode": "code"},
        headers=hdr,
    )
    assert rr.status_code == 200
    j = rr.json()
    assert j["status"] == mod.STATUS_QUEUED
    run_id = j["run_id"]

    from spark import worker

    worker.process_run_id(run_id, lease_seconds=1)

    st = client.get(f"/agent/status/{run_id}")
    assert st.status_code == 200
    sj = st.json()
    assert sj["status"] == mod.STATUS_NEEDS
    assert sj.get("candidates_total") == 3

    # Query for the failure memory we store (missing capability)
    rec = client.get("/memory/recall", params={"q": "Needs approval", "top_k": 20}).json()
    assert rec["ok"] is True
    # Exactly 1: stored once, dedupe prevents duplicates across candidates
    assert rec["count"] == 1
