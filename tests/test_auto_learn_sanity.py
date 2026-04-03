
import importlib
import uuid
import json

import pytest
from fastapi.testclient import TestClient

def _insert_attempt(mod, *, run_id: str, attempt: int, candidate: int, status: str, prompt: str, stdout: str = "", stderr: str = "", error: str = "", score: int = 0):
    row = {
        "run_id": run_id,
        "created_ts": mod._now(),
        "status": status,
        "attempt": attempt,
        "cwd": "",
        "prompt": prompt,
        "code": "# test",
        "warnings": json.dumps([]),
        "approvals": json.dumps({}),
        "stdout": stdout,
        "stderr": stderr,
        "error": error,
        "candidate": candidate,
        "candidate_attempt": 1,
        "candidate_score": score,
        "outcome_reason": "{}",
    }
    mod._validate_row_invariants(row)
    with mod.db() as conn:
        mod._persist_attempt_only(conn, row)
    return row

@pytest.fixture()
def mod(monkeypatch, tmp_path):
    monkeypatch.setenv("TESTING", "1")
    monkeypatch.setenv("SPARK_ADMIN_TOKEN", "change-me-super-secret")
    monkeypatch.setenv("ADMIN_TOKEN", "change-me-super-secret")  # compat
    m = importlib.import_module("spark.api_server")
    m = importlib.reload(m)

    # isolate DB per test
    m.STATE.db_path = str(tmp_path / "spark_test.db")
    with m.db() as conn:
        m.ensure_db_schema(conn)
        conn.commit()

    # ensure state is ready and auto_learn togglable
    m._ensure_state_initialized()
    return m

@pytest.fixture()
def client(mod):
    return TestClient(mod.app)

def _recall(client: TestClient, *, mem_type: str, run_id: str):
    r = client.post(
        "/memory/recall",
        json={"query": "", "top_k": 50, "filters": {"type": mem_type, "project": "spark", "run_id": run_id}},
    )
    assert r.status_code == 200
    return r.json()["items"]

def test_auto_learn_stores_winner_and_important_non_winner_only(mod, client):
    mod.STATE.settings.auto_learn = True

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

    # Non-winner IMPORTANT failure -> should be stored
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

    mod._auto_learn_from_run(run_id, winner_row=winner)

    success = _recall(client, mem_type="success", run_id=run_id)
    failure = _recall(client, mem_type="failure", run_id=run_id)

    assert any("SUCCESS_PATTERN" in (it.get("text", "") or "") for it in success)
    assert any("EMPTY_OUTPUT" in (it.get("text","") or "") or "empty_output" in (it.get("text","") or "").lower() for it in failure)

    # Ensure non-winner success not stored
    assert not any("ok" in (it.get("text","") or "") for it in success)

def test_auto_learn_disabled_does_not_store(mod, client):
    mod.STATE.settings.auto_learn = False
    run_id = uuid.uuid4().hex[:12]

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

    success = _recall(client, mem_type="success", run_id=run_id)
    assert success == []
