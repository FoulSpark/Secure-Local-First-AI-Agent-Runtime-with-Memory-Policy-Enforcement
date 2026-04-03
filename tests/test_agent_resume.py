from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient

import spark.api_server as api


@pytest.fixture()
def client_resume(monkeypatch):
    # Reuse global client fixture behavior but ensure TESTING flags are set.
    monkeypatch.setenv("TESTING", "1")
    monkeypatch.setenv("MEMORY_ADMIN_TOKEN", "change-me-super-secret")
    monkeypatch.setenv("MEM_BACKEND", "in_memory")
    monkeypatch.setenv("MEM_PROJECT", "spark")

    from spark.api_server import app

    with TestClient(app) as c:
        yield c


def _recall_success_for_run(client: TestClient, run_id: str):
    r = client.post(
        "/memory/recall",
        json={"query": "", "top_k": 50, "filters": {"type": "success", "project": "spark", "run_id": run_id}},
    )
    assert r.status_code == 200
    return r.json().get("items", [])


def test_agent_resume_executes_pending_needs_and_learns_success(client_resume: TestClient, monkeypatch):
    """
    End-to-end (DB + API):
      - Seed a run with a needs_approval attempt (fs required).
      - /capabilities/grant fs is called.
      - /agent/resume/{run_id} executes the stored code (no regen) and succeeds.
      - Auto-learn stores at least one success memory for that run_id.
    """

    # Arrange: seed a pending needs_approval attempt directly in the DB.
    run_id = uuid.uuid4().hex[:12]

    code = "import os\nprint('ok')\n"
    prompt = "list files safely"

    # Make risk_scan classify this as needing fs.
    monkeypatch.setattr(api, "risk_scan", lambda c: ["Imports risky module: os"])

    with api.db() as conn:
        api.ensure_db_schema(conn)
        needs_row = {
            "run_id": run_id,
            "created_ts": api._now(),
            "status": api.STATUS_NEEDS,
            "attempt": 1,
            "cwd": "",
            "prompt": prompt,
            "code": code,
            "warnings": '["Imports risky module: os"]',
            "approvals": "{}",
            "stdout": "",
            "stderr": "",
            "error": "",
            "candidate": 1,
            "candidate_attempt": 1,
            "candidate_score": 0,
            "outcome_reason": "{}",
        }
        api._save_attempt(conn, needs_row)
        conn.commit()

    # Sanity: history shows a single needs_approval attempt.
    h0 = client_resume.get(f"/agent/history/{run_id}")
    assert h0.status_code == 200
    attempts0 = h0.json()["attempts"]
    assert len(attempts0) == 1
    assert attempts0[0]["status"] == api.STATUS_NEEDS

    # Step 2: grant fs capability
    g = client_resume.post("/capabilities/grant", json={"capability": "fs", "ttl_minutes": 10, "reason": "test"})
    assert g.status_code == 200
    assert g.json()["ok"] is True

    # Step 3: execute stored code via resume (no regen).
    monkeypatch.setattr(api, "execute_python", lambda *a, **k: ("ok\n", "", None))

    rr = client_resume.post(f"/agent/resume/{run_id}")
    assert rr.status_code == 200
    rj = rr.json()
    assert rj["status"] == api.STATUS_SUCCESS

    # Verify attempt history: first needs_approval, then a later attempt that succeeded.
    h = client_resume.get(f"/agent/history/{run_id}")
    assert h.status_code == 200
    attempts = h.json()["attempts"]
    # At least 2 attempts, first one needs_approval, last one success.
    assert len(attempts) >= 2
    assert attempts[0]["status"] == api.STATUS_NEEDS
    assert attempts[-1]["status"] == api.STATUS_SUCCESS

    # Auto-learn must have recorded at least one success memory for this run.
    success_items = _recall_success_for_run(client_resume, run_id)
    assert len(success_items) >= 1


def test_resume_policy_block_returns_persisted_attempt(client_resume: TestClient, monkeypatch):
    """
    When resume hits policy_block, we persist a new attempt (new_attempt = attempt_no + 1)
    and MUST return attempt=new_attempt in the response (same as persisted).
    """
    run_id = uuid.uuid4().hex[:12]
    prompt = "use os"
    code = "import os\nprint(1)"

    monkeypatch.setattr(api, "risk_scan", lambda c: ["Imports risky module: os"])

    with api.db() as conn:
        api.ensure_db_schema(conn)
        api._ensure_grants_table(conn)
        needs_row = {
            "run_id": run_id,
            "created_ts": api._now(),
            "status": api.STATUS_NEEDS,
            "attempt": 1,
            "cwd": "",
            "prompt": prompt,
            "code": code,
            "warnings": '["Imports risky module: os"]',
            "approvals": "{}",
            "stdout": "",
            "stderr": "",
            "error": "",
            "candidate": 1,
            "candidate_attempt": 1,
            "candidate_score": 0,
            "outcome_reason": "{}",
        }
        api._save_attempt(conn, needs_row)
        conn.commit()

    # Make risk_scan return a warning that triggers policy_block (HARD_BLOCK_MARKERS)
    monkeypatch.setattr(
        api,
        "risk_scan",
        lambda c: ["Path traversal attempt: detected in code"],
    )

    rr = client_resume.post(f"/agent/resume/{run_id}")
    assert rr.status_code == 200
    rj = rr.json()
    assert rj["status"] == api.STATUS_BLOCKED

    # Response must return attempt=2 (new_attempt), since we persisted attempt 2
    assert rj["attempt"] == 2

    # Verify history: we have attempt 1 (needs) and attempt 2 (blocked)
    h = client_resume.get(f"/agent/history/{run_id}")
    attempts = h.json()["attempts"]
    assert len(attempts) >= 2
    assert attempts[0]["attempt"] == 1
    assert attempts[0]["status"] == api.STATUS_NEEDS
    assert attempts[-1]["attempt"] == 2
    assert attempts[-1]["status"] == api.STATUS_BLOCKED

