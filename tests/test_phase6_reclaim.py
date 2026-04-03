import os
import time
import uuid

from fastapi.testclient import TestClient


def _admin_headers() -> dict:
    # In tests, admin token may be empty (ALLOW_MISSING_ADMIN_TOKEN=1), but
    # sending a header is harmless and works when configured.
    token = os.getenv("SPARK_ADMIN_TOKEN") or os.getenv("ADMIN_TOKEN") or ""
    return {"X-Admin-Token": token} if token else {"X-Admin-Token": ""}


def test_reclaim_stale_running_job_to_queued(tmp_path, monkeypatch):
    # Point DB to temp path
    db_path = tmp_path / "spark_reclaim.db"
    monkeypatch.setenv("DB_PATH", str(db_path))
    monkeypatch.setenv("SPARK_DB_PATH", str(db_path))
    monkeypatch.setenv("TESTING", "1")
    monkeypatch.setenv("ALLOW_MISSING_ADMIN_TOKEN", "1")

    from spark import api_server

    # Create a stale running job directly.
    run_id = uuid.uuid4().hex[:12]
    job_id = uuid.uuid4().hex[:12]
    stale_ts = "2000-01-01 00:00:00"

    with api_server.db() as conn:
        api_server.ensure_db_schema(conn)
        api_server._ensure_job_queue_table(conn)
        conn.execute(
            """
            INSERT INTO job_queue(
              job_id, run_id, status, idempotency_key, payload_json,
              created_ts, started_ts, finished_ts,
              locked_by, locked_ts,
              cancel_requested, last_error
            ) VALUES (?, ?, 'running', NULL, ?, ?, NULL, NULL, ?, ?, 0, NULL)
            """,
            (job_id, run_id, "{}", stale_ts, "dead", stale_ts),
        )
        conn.commit()

    # Worker should reclaim on claim attempt
    from spark import worker

    os.environ["SPARK_WORKER_ID"] = "worker-test"
    # Call reaper directly so this test is deterministic (claim_one may
    # reclaim and then claim in the same pass, obscuring intermediate state).
    with api_server.db() as conn:
        worker._reclaim_stale_leases(conn, lease_seconds=1, now_iso=worker._utc_now_iso_seconds(), worker_id="worker-test")
        conn.commit()

    # Verify stale lease was reclaimed back to queued
    with api_server.db() as conn:
        row = conn.execute(
            "SELECT status, locked_by, locked_ts FROM job_queue WHERE run_id=? LIMIT 1",
            (run_id,),
        ).fetchone()
        assert row is not None
        assert str(row[0]) == "queued"
        assert row[1] is None
        assert row[2] is None

    # Now claim it deterministically using the same connection
    with api_server.db() as conn:
        job = worker.claim_one(lease_seconds=1, run_id=run_id, conn=conn)
        conn.commit()
    assert job is not None
    assert job.run_id == run_id

    # Verify job is running and locked to new worker
    with api_server.db() as conn:
        row = conn.execute(
            "SELECT status, locked_by FROM job_queue WHERE run_id=? LIMIT 1",
            (run_id,),
        ).fetchone()
        assert row is not None
        assert str(row[0]) == "running"
        assert str(row[1]) == "worker-test"


def test_queue_observability_endpoints(tmp_path, monkeypatch):
    db_path = tmp_path / "spark_queue_obs.db"
    monkeypatch.setenv("DB_PATH", str(db_path))
    monkeypatch.setenv("TESTING", "1")
    monkeypatch.setenv("ALLOW_MISSING_ADMIN_TOKEN", "1")

    from spark import api_server

    app = api_server.app
    client = TestClient(app)

    # seed a queued job
    req = {"prompt": "print('obs')", "cwd": ""}
    r = client.post("/agent/run", json=req)
    assert r.status_code == 200

    s = client.get("/queue/stats", headers=_admin_headers())
    assert s.status_code == 200
    j = s.json()
    assert j["ok"] is True
    assert "counts" in j

    q = client.get("/queue/jobs", params={"status": "queued", "limit": 10}, headers=_admin_headers())
    assert q.status_code == 200
    jj = q.json()
    assert jj["ok"] is True
    assert isinstance(jj.get("items"), list)
    assert len(jj["items"]) >= 1

    run_id = r.json()["run_id"]
    one = client.get(f"/queue/job/{run_id}", headers=_admin_headers())
    assert one.status_code == 200
    j1 = one.json()
    assert j1["ok"] is True
    assert j1["item"]["run_id"] == run_id
