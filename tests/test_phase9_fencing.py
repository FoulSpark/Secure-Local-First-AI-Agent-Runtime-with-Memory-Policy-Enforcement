import uuid


def _mk_db(tmp_path, monkeypatch, name: str):
    db_path = tmp_path / name
    monkeypatch.setenv("DB_PATH", str(db_path))
    monkeypatch.setenv("SPARK_DB_PATH", str(db_path))
    monkeypatch.setenv("TESTING", "1")
    monkeypatch.setenv("ALLOW_MISSING_ADMIN_TOKEN", "1")
    return db_path


def test_fencing_prevents_late_finisher_overwrite(tmp_path, monkeypatch):
    _mk_db(tmp_path, monkeypatch, "spark_phase9_fence.db")

    from spark import api_server
    from spark import worker

    run_id = uuid.uuid4().hex[:12]
    job_id = uuid.uuid4().hex[:12]

    with api_server.db() as conn:
        api_server.ensure_db_schema(conn)
        api_server._ensure_job_queue_table(conn)

        conn.execute(
            """
            INSERT INTO job_queue(job_id, run_id, status, idempotency_key, payload_json, created_ts, started_ts, finished_ts,
                                 locked_by, locked_ts, lock_token, cancel_requested, last_error)
            VALUES (?, ?, 'queued', NULL, '{}', '2000-01-01 00:00:00', NULL, NULL, NULL, NULL, NULL, 0, NULL)
            """,
            (job_id, run_id),
        )
        conn.commit()

    # Worker A claims
    with api_server.db() as conn_a:
        a = worker.claim_one(lease_seconds=1, locked_by="worker-a", run_id=run_id, conn=conn_a)
        conn_a.commit()
        assert a is not None
        token_a = a.lock_token

    # Force the lock to be stale relative to lease_seconds by setting locked_ts far in the past,
    # then run the reaper.
    with api_server.db() as conn:
        conn.execute(
            "UPDATE job_queue SET locked_ts=? WHERE run_id=?",
            (worker._utc_minus_seconds_iso_seconds(10), run_id),
        )
        conn.commit()

    # Simulate lease expiry and reclaim
    with api_server.db() as conn_r:
        worker._reclaim_stale_leases(conn_r, lease_seconds=1, now_iso=worker._utc_now_iso_seconds(), worker_id="reaper")
        conn_r.commit()

    with api_server.db() as conn:
        rowq = conn.execute("SELECT status, locked_by, lock_token FROM job_queue WHERE run_id=? LIMIT 1", (run_id,)).fetchone()
        assert rowq is not None
        assert str(rowq[0]) == "queued"
        assert rowq[1] is None
        assert rowq[2] is None

    # Worker B claims
    with api_server.db() as conn_b:
        b = worker.claim_one(lease_seconds=30, locked_by="worker-b", run_id=run_id, conn=conn_b)
        conn_b.commit()
        assert b is not None
        token_b = b.lock_token
        assert token_b != token_a

    # Late finisher from A tries to mark done using its old token -> should not update
    with api_server.db() as conn:
        worker._mark_queue_status(
            conn,
            job_id=job_id,
            status=worker.Q_DONE,
            finished_ts=worker._utc_now_iso_seconds(),
            last_error=None,
            run_id=run_id,
            locked_by="worker-a",
            lock_token=token_a,
        )
        conn.commit()

        row = conn.execute("SELECT status, locked_by, lock_token FROM job_queue WHERE run_id=? LIMIT 1", (run_id,)).fetchone()
        assert row is not None
        assert str(row[0]) == "running"
        assert str(row[1]) == "worker-b"
        assert str(row[2]) == token_b

    # Now B finishes with correct token
    with api_server.db() as conn:
        worker._mark_queue_status(
            conn,
            job_id=job_id,
            status=worker.Q_DONE,
            finished_ts=worker._utc_now_iso_seconds(),
            last_error=None,
            run_id=run_id,
            locked_by="worker-b",
            lock_token=token_b,
        )
        conn.commit()

        row2 = conn.execute("SELECT status FROM job_queue WHERE run_id=? LIMIT 1", (run_id,)).fetchone()
        assert row2 is not None
        assert str(row2[0]) == "done"
