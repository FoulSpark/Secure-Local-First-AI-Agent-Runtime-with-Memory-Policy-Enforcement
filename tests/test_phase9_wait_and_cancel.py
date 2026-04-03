import uuid

from fastapi.testclient import TestClient


def _mk_db(tmp_path, monkeypatch, name: str):
    db_path = tmp_path / name
    monkeypatch.setenv("DB_PATH", str(db_path))
    monkeypatch.setenv("SPARK_DB_PATH", str(db_path))
    monkeypatch.setenv("TESTING", "1")
    monkeypatch.setenv("ALLOW_MISSING_ADMIN_TOKEN", "1")
    return db_path


def test_agent_wait_times_out_with_non_terminal(tmp_path, monkeypatch):
    _mk_db(tmp_path, monkeypatch, "spark_phase9_wait.db")

    from spark.api_server import app

    client = TestClient(app)

    r = client.post("/agent/run", json={"prompt": "print('x')", "candidates": 1})
    assert r.status_code == 200
    run_id = r.json()["run_id"]

    r2 = client.get(f"/agent/wait/{run_id}?timeout_seconds=1&poll_ms=50")
    assert r2.status_code == 200
    body = r2.json()
    assert body["run_id"] == run_id
    assert body["status"] in {"queued", "running", "needs_approval"}


def test_cancel_queued_is_immediate(tmp_path, monkeypatch):
    _mk_db(tmp_path, monkeypatch, "spark_phase9_cancel_queued.db")

    from spark.api_server import app
    from spark import api_server

    client = TestClient(app)

    r = client.post("/agent/run", json={"prompt": "print('x')", "candidates": 1})
    assert r.status_code == 200
    run_id = r.json()["run_id"]

    c = client.post(f"/agent/cancel/{run_id}")
    assert c.status_code == 200
    assert c.json()["canceled_mode"] == "queued_immediate"

    with api_server.db() as conn:
        row = conn.execute(
            "SELECT status, cancel_requested, finished_ts, locked_by, locked_ts FROM job_queue WHERE run_id=? LIMIT 1",
            (run_id,),
        ).fetchone()
        assert row is not None
        assert str(row[0]) == "canceled"
        assert int(row[1] or 0) == 1
        assert str(row[2] or "").strip() != ""
        assert row[3] is None
        assert row[4] is None

        run = api_server.get_run(conn, run_id)
        assert run is not None
        assert (run.get("status") or "").strip() == api_server.STATUS_CANCELED


def test_cancel_running_is_cooperative_flag_only(tmp_path, monkeypatch):
    _mk_db(tmp_path, monkeypatch, "spark_phase9_cancel_running.db")

    from spark.api_server import app
    from spark import api_server

    client = TestClient(app)

    run_id = uuid.uuid4().hex[:12]
    job_id = uuid.uuid4().hex[:12]

    with api_server.db() as conn:
        api_server.ensure_db_schema(conn)
        api_server._ensure_job_queue_table(conn)
        api_server._save_run(
            conn,
            {
                "run_id": run_id,
                "created_ts": api_server._now(),
                "status": api_server.STATUS_RUNNING,
                "attempt": 0,
                "cwd": "",
                "prompt": "x",
                "code": "",
                "warnings": "[]",
                "approvals": "{}",
                "stdout": "",
                "stderr": "",
                "error": "",
            },
        )
        conn.execute(
            """
            INSERT INTO job_queue(job_id, run_id, status, idempotency_key, payload_json, created_ts, started_ts, finished_ts,
                                 locked_by, locked_ts, cancel_requested, last_error)
            VALUES (?, ?, 'running', NULL, '{}', '2000-01-01 00:00:00', NULL, NULL, 'worker-a', '2000-01-01 00:00:00', 0, NULL)
            """,
            (job_id, run_id),
        )
        conn.commit()

    c = client.post(f"/agent/cancel/{run_id}")
    assert c.status_code == 200
    assert c.json()["canceled_mode"] == "running_requested"

    with api_server.db() as conn:
        row = conn.execute("SELECT status, cancel_requested FROM job_queue WHERE run_id=? LIMIT 1", (run_id,)).fetchone()
        assert row is not None
        assert str(row[0]) == "running"
        assert int(row[1] or 0) == 1

    s = client.get(f"/agent/status/{run_id}")
    assert s.status_code == 200
    assert bool(s.json().get("cancel_requested")) is True
