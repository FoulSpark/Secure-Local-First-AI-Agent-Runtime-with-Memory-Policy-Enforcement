import os
import uuid
import sqlite3
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient


@pytest.fixture()
def mod(monkeypatch, tmp_path):
    """
    Import spark.api_server and reset STATE to a clean isolated DB + in-memory memory.
    """
    monkeypatch.setenv("TESTING", "1")
    monkeypatch.setenv("ALLOW_CODE_MODE", "1")
    monkeypatch.setenv("SPARK_ADMIN_TOKEN", "test_admin")
    monkeypatch.setenv("SPARK_MEMORY_ADMIN_TOKEN", "test_mem_admin")

    # Important: your package import
    from spark import api_server as m

    # Isolate DB
    db_path = tmp_path / "spark_test.db"
    m.STATE.db_path = str(db_path)

    # Ensure schema exists
    with m.db() as conn:
        m.ensure_db_schema(conn)

    # Force in-memory memory backend (reset per test)
    # NOTE: these classes exist in your codebase; if names differ, adjust.
    m.STATE.memory = m.DedupeMemoryService(m.InMemoryMemoryService())

    # Minimal settings expected by _auto_learn_from_run
    m.STATE.settings = SimpleNamespace(
        auto_learn=True,
        auto_learn_min_score=0,          # keep permissive for tests
        auto_learn_max_text_chars=800,
        mem_project="spark",
    )

    return m


@pytest.fixture()
def client(mod):
    return TestClient(mod.app)


def _insert_attempt(mod, *, run_id: str, attempt: int, candidate: int, status: str,
                   prompt: str = "p", code: str = "print('x')",
                   stdout: str = "", stderr: str = "", error: str = "",
                   score: int = 1000):
    """
    Insert an agent_attempts row using the same persistence helper as your server.
    """
    row = {
        "run_id": run_id,
        "created_ts": mod._now(),
        "status": status,
        "attempt": attempt,
        "cwd": "",
        "prompt": prompt,
        "code": code,
        "warnings": "[]",
        "approvals": "{}",
        "stdout": stdout,
        "stderr": stderr,
        "error": error,
        "candidate": candidate,
        "candidate_attempt": 1,
        "candidate_score": score,
        "outcome_reason": "{}",
    }
    with mod.db() as conn:
        mod._persist_attempt_only(conn, row)
        conn.commit()
    return row


def _recall(client, *, mem_type: str, run_id: str, project: str = "spark", top_k: int = 50):
    r = client.post(
        "/memory/recall",
        json={"query": "", "top_k": top_k, "filters": {"type": mem_type, "project": project, "run_id": run_id}},
    )
    assert r.status_code == 200
    return r.json().get("items", [])


def test_auto_learn_stores_winner_and_important_non_winner_only(mod, client):
    run_id = uuid.uuid4().hex[:12]

    # Non-winner SUCCESS (should NOT be stored)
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

    # Non-winner IMPORTANT failure (EMPTY_OUTPUT) -> should be stored
    _insert_attempt(
        mod,
        run_id=run_id,
        attempt=2,
        candidate=2,
        status=mod.STATUS_FAILED,
        prompt="do thing",
        stdout="",
        error="EMPTY_OUTPUT: code ran but produced no output.",
        score=100,
    )

    # Winner SUCCESS -> should be stored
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

    # Trigger auto-learn
    mod._auto_learn_from_run(run_id, winner_row=winner)

    success_items = _recall(client, mem_type="success", run_id=run_id)
    failure_items = _recall(client, mem_type="failure", run_id=run_id)

    # Winner success learned exactly once
    assert len(success_items) == 1
    assert "SUCCESS_PATTERN" in (success_items[0].get("text") or "")

    # Important non-winner failure learned
    assert len(failure_items) == 1
    t = (failure_items[0].get("text") or "")
    assert "EMPTY_OUTPUT" in t or "empty_output" in t


def test_auto_learn_disabled_does_not_store(mod, client):
    run_id = uuid.uuid4().hex[:12]

    mod.STATE.settings.auto_learn = False

    winner = _insert_attempt(
        mod,
        run_id=run_id,
        attempt=1,
        candidate=1,
        status=mod.STATUS_SUCCESS,
        prompt="do thing",
        stdout="done\n",
        score=1200,
    )

    mod._auto_learn_from_run(run_id, winner_row=winner)

    assert _recall(client, mem_type="success", run_id=run_id) == []
    assert _recall(client, mem_type="failure", run_id=run_id) == []


def test_integration_single_candidate_success_triggers_auto_learn(mod, client, monkeypatch):
    """
    End-to-end-ish: call /agent/run and verify a success memory appears.
    This assumes your TESTING codegen produces a successful print for the prompt.
    """
    mod.STATE.settings.auto_learn = True

    r = client.post("/agent/run", json={"prompt": "Write Python that prints hello", "candidates": 1})
    assert r.status_code == 200
    data = r.json()
    run_id = data["run_id"]
    assert data["status"] == mod.STATUS_QUEUED

    from spark import worker

    worker.process_run_id(run_id, lease_seconds=1)

    st = client.get(f"/agent/status/{run_id}")
    assert st.status_code == 200
    assert st.json()["status"] == mod.STATUS_SUCCESS

    success_items = _recall(client, mem_type="success", run_id=run_id)
    assert len(success_items) >= 1


def test_auto_learn_ignores_non_winner_random_failure(mod, client):
    """
    Non-winner failures that do NOT match important patterns (empty_output, stderr_output, policy, missing_capability, etc.)
    must not be stored as failure memories.
    """
    run_id = uuid.uuid4().hex[:12]

    # Non-winner FAILED with a random error that should NOT be treated as important.
    _insert_attempt(
        mod,
        run_id=run_id,
        attempt=1,
        candidate=1,
        status=mod.STATUS_FAILED,
        prompt="do thing",
        stdout="",
        stderr="",
        error="ValueError: something unexpected",
        score=100,
    )

    # Winner SUCCESS -> should be stored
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

    mod._auto_learn_from_run(run_id, winner_row=winner)

    success_items = _recall(client, mem_type="success", run_id=run_id)
    failure_items = _recall(client, mem_type="failure", run_id=run_id)

    # Winner success learned
    assert len(success_items) == 1
    # Non-important failure should NOT be learned
    assert failure_items == []


def test_auto_learn_exhausted_retries_failure_learned_once(mod, client):
    """
    When multiple attempts fail with EXHAUSTED_RETRIES semantics, auto-learn should
    record a single failure memory (deduped by failure signature).
    """
    run_id = uuid.uuid4().hex[:12]

    # Two FAILED attempts with the same EXHAUSTED_RETRIES-style error.
    err_text = "EXHAUSTED_RETRIES: Failed after 3 attempts. Last error: timeout"

    _insert_attempt(
        mod,
        run_id=run_id,
        attempt=1,
        candidate=1,
        status=mod.STATUS_FAILED,
        prompt="do thing",
        stdout="",
        stderr="",
        error=err_text,
        score=-100,
    )

    _insert_attempt(
        mod,
        run_id=run_id,
        attempt=2,
        candidate=1,
        status=mod.STATUS_FAILED,
        prompt="do thing",
        stdout="",
        stderr="",
        error=err_text,
        score=-100,
    )

    # Winner is the last failed attempt (for this test).
    winner = _insert_attempt(
        mod,
        run_id=run_id,
        attempt=3,
        candidate=1,
        status=mod.STATUS_FAILED,
        prompt="do thing",
        stdout="",
        stderr="",
        error=err_text,
        score=-50,
    )

    mod._auto_learn_from_run(run_id, winner_row=winner)

    failure_items = _recall(client, mem_type="failure", run_id=run_id)

    # Dedupe layer should ensure we only get one memory item for this failure signature.
    assert len(failure_items) == 1
    txt = (failure_items[0].get("text") or "")
    assert "EXHAUSTED_RETRIES" in txt or "exhausted_retries" in txt.lower()
