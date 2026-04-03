import os
import time
import uuid

from fastapi.testclient import TestClient


def _mk_db(tmp_path, monkeypatch, name: str):
    db_path = tmp_path / name
    monkeypatch.setenv("DB_PATH", str(db_path))
    monkeypatch.setenv("SPARK_DB_PATH", str(db_path))
    monkeypatch.setenv("TESTING", "1")
    monkeypatch.setenv("ALLOW_MISSING_ADMIN_TOKEN", "1")
    return db_path


def test_worker_heartbeat_updates(tmp_path, monkeypatch):
    _mk_db(tmp_path, monkeypatch, "spark_phase7_hb.db")

    from spark import api_server
    from spark import worker

    with api_server.db() as conn:
        api_server.ensure_db_schema(conn)
        api_server._ensure_worker_heartbeats_table(conn)
        conn.execute("DELETE FROM worker_heartbeats")
        conn.commit()

        worker._heartbeat_upsert(conn, worker_id="worker-test")
        conn.commit()

        row = conn.execute(
            "SELECT worker_id, last_seen_ts FROM worker_heartbeats WHERE worker_id=? LIMIT 1",
            ("worker-test",),
        ).fetchone()
        assert row is not None
        assert str(row[0]) == "worker-test"
        assert str(row[1] or "").strip() != ""


def test_lease_renewal_prevents_reclaim(tmp_path, monkeypatch):
    _mk_db(tmp_path, monkeypatch, "spark_phase7_renew.db")

    from spark import api_server
    from spark import worker

    run_id = uuid.uuid4().hex[:12]
    job_id = uuid.uuid4().hex[:12]

    with api_server.db() as conn:
        api_server.ensure_db_schema(conn)
        api_server._ensure_job_queue_table(conn)

        # Insert a running job with a stale lock, then renew it so reaper shouldn't reclaim.
        conn.execute(
            """
            INSERT INTO job_queue(job_id, run_id, status, idempotency_key, payload_json, created_ts, started_ts, finished_ts,
                                 locked_by, locked_ts, cancel_requested, last_error)
            VALUES (?, ?, 'running', NULL, '{}', '2000-01-01 00:00:00', NULL, NULL, ?, '2000-01-01 00:00:00', 0, NULL)
            """,
            (job_id, run_id, "worker-test"),
        )
        conn.commit()

        # Renew lease to now
        worker.renew_lease(conn, run_id=run_id, worker_id="worker-test")
        conn.commit()

        # Reaper with lease_seconds=1 should not reclaim because locked_ts was renewed.
        worker._reclaim_stale_leases(conn, lease_seconds=1, now_iso=worker._utc_now_iso_seconds(), worker_id="worker-test")
        conn.commit()

        row = conn.execute(
            "SELECT status, locked_by, locked_ts FROM job_queue WHERE run_id=? LIMIT 1",
            (run_id,),
        ).fetchone()
        assert row is not None
        assert str(row[0]) == "running"
        assert str(row[1]) == "worker-test"
        assert str(row[2] or "").strip() != ""


def test_multi_worker_claim_is_atomic(tmp_path, monkeypatch):
    _mk_db(tmp_path, monkeypatch, "spark_phase7_claim.db")

    from spark import api_server
    from spark import worker

    run_id = uuid.uuid4().hex[:12]
    job_id = uuid.uuid4().hex[:12]

    with api_server.db() as conn:
        api_server.ensure_db_schema(conn)
        api_server._ensure_job_queue_table(conn)
        conn.execute("DELETE FROM job_queue")
        conn.execute(
            """
            INSERT INTO job_queue(job_id, run_id, status, idempotency_key, payload_json, created_ts, started_ts, finished_ts,
                                 locked_by, locked_ts, cancel_requested, last_error)
            VALUES (?, ?, 'queued', NULL, '{}', '2000-01-01 00:00:00', NULL, NULL, NULL, NULL, 0, NULL)
            """,
            (job_id, run_id),
        )
        conn.commit()

    # Use separate connections
    with api_server.db() as conn_a:
        j1 = worker.claim_one(lease_seconds=30, locked_by="worker-a", conn=conn_a)
        conn_a.commit()

    with api_server.db() as conn_b:
        j2 = worker.claim_one(lease_seconds=30, locked_by="worker-b", conn=conn_b)
        conn_b.commit()

    assert (j1 is None) != (j2 is None)

    winner = j1 or j2
    assert winner is not None

    with api_server.db() as conn:
        row = conn.execute("SELECT status, locked_by FROM job_queue WHERE run_id=? LIMIT 1", (run_id,)).fetchone()
        assert row is not None
        assert str(row[0]) == "running"
        assert str(row[1]) in {"worker-a", "worker-b"}


def test_dead_worker_recovery_reclaim_and_reclaim(tmp_path, monkeypatch):
    _mk_db(tmp_path, monkeypatch, "spark_phase7_recover.db")

    from spark import api_server
    from spark import worker

    run_id = uuid.uuid4().hex[:12]
    job_id = uuid.uuid4().hex[:12]

    with api_server.db() as conn:
        api_server.ensure_db_schema(conn)
        api_server._ensure_job_queue_table(conn)

        # Simulate worker A claimed and died long ago
        conn.execute(
            """
            INSERT INTO job_queue(job_id, run_id, status, idempotency_key, payload_json, created_ts, started_ts, finished_ts,
                                 locked_by, locked_ts, cancel_requested, last_error)
            VALUES (?, ?, 'running', NULL, '{}', '2000-01-01 00:00:00', NULL, NULL, 'worker-a', '2000-01-01 00:00:00', 0, NULL)
            """,
            (job_id, run_id),
        )
        conn.commit()

        # Reap stale lease
        worker._reclaim_stale_leases(conn, lease_seconds=1, now_iso=worker._utc_now_iso_seconds(), worker_id="worker-b")
        conn.commit()

        row = conn.execute("SELECT status, locked_by, locked_ts FROM job_queue WHERE run_id=? LIMIT 1", (run_id,)).fetchone()
        assert row is not None
        assert str(row[0]) == "queued"
        assert row[1] is None
        assert row[2] is None

        # Worker B claims it
        job = worker.claim_one(lease_seconds=30, run_id=run_id, locked_by="worker-b", conn=conn)
        conn.commit()
        assert job is not None
        assert job.run_id == run_id

        row2 = conn.execute("SELECT status, locked_by FROM job_queue WHERE run_id=? LIMIT 1", (run_id,)).fetchone()
        assert row2 is not None
        assert str(row2[0]) == "running"
        assert str(row2[1]) == "worker-b"
