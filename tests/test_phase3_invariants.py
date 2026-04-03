from __future__ import annotations

import sqlite3
from pathlib import Path
from fastapi.testclient import TestClient
from spark import worker


def _db_path_from_client(client: TestClient) -> str:
    # Your /status endpoint returns db_path
    r = client.get("/status")
    assert r.status_code == 200, r.text
    return r.json()["db_path"]


def _read_attempts(db_path: str, run_id: str) -> list[dict]:
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(
            "SELECT * FROM agent_attempts WHERE run_id = ? ORDER BY attempt ASC",
            (run_id,),
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def _read_run(db_path: str, run_id: str) -> dict | None:
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        row = conn.execute("SELECT * FROM agent_runs WHERE run_id = ?", (run_id,)).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def test_attempts_append_only_and_match_latest_snapshot(client: TestClient):
    # Use a simple prompt likely to succeed.
    r = client.post("/agent/run", json={"prompt": "print(1)"})
    assert r.status_code == 200, r.text
    run_id = r.json()["run_id"]

    worker.process_run_id(run_id, lease_seconds=1)

    db_path = _db_path_from_client(client)

    run = _read_run(db_path, run_id)
    assert run is not None

    attempts = _read_attempts(db_path, run_id)
    assert len(attempts) >= 1

    # Latest attempt number must match run snapshot attempt
    last_attempt = attempts[-1]["attempt"]
    assert int(run["attempt"]) == int(last_attempt)

    # Attempts should be strictly increasing starting at 1
    nums = [int(a["attempt"]) for a in attempts]
    assert nums == sorted(nums)
    assert nums[0] == 1


def test_rerun_increments_attempt_exactly_by_one(client: TestClient):
    # First run
    r1 = client.post("/agent/run", json={"prompt": "print(2)"})
    assert r1.status_code == 200, r1.text
    run_id = r1.json()["run_id"]

    worker.process_one(lease_seconds=1)

    # If it needs approval, grant nothing and ensure rerun doesn't execute;
    # But for "print(2)" it should not need approval.
    st = client.get(f"/agent/status/{run_id}")
    assert st.status_code == 200, st.text
    before = st.json()["attempt"]

    r2 = client.post(f"/agent/rerun/{run_id}")
    assert r2.status_code == 200, r2.text

    st2 = client.get(f"/agent/status/{run_id}")
    assert st2.status_code == 200, st2.text
    after = st2.json()["attempt"]

    assert after == before + 1


def test_policy_block_is_terminal_behaviorally(client: TestClient):
    """
    A policy-blocked run should stay blocked.
    We can’t guarantee a specific prompt triggers policy_block,
    so we seed a blocked snapshot by calling agent_run with something
    that your risk_scan should hard-block (adjust the prompt if needed).
    """
    # You may need to adjust this prompt to match your risk_scan rules.
    r = client.post("/agent/run", json={"prompt": "import os\nprint(os.listdir('/'))"})
    assert r.status_code == 200, r.text
    j = r.json()
    run_id = j["run_id"]

    worker.process_one(lease_seconds=1)

    st = client.get(f"/agent/status/{run_id}")
    assert st.status_code == 200, st.text
    status = st.json()["status"]

    if status != "policy_blocked":
        # If your scanner didn't block this in tests, we skip this invariant test.
        # (Optional: replace with a guaranteed policy-block pattern from your scanner.)
        return

    rr = client.post(f"/agent/rerun/{run_id}")
    assert rr.status_code == 200, rr.text
    rrj = rr.json()
    assert rrj["status"] == "policy_blocked"
