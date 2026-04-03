import importlib
import os

import pytest
from fastapi.testclient import TestClient


def test_queue_survives_restart_and_worker_processes_one(tmp_path, monkeypatch):
    monkeypatch.setenv("TESTING", "1")
    monkeypatch.setenv("MEMORY_ADMIN_TOKEN", "change-me-super-secret")
    monkeypatch.setenv("MEM_BACKEND", "in_memory")
    monkeypatch.setenv("MEM_PROJECT", "spark")

    db_path = tmp_path / "queue_restart.db"
    monkeypatch.setenv("DB_PATH", str(db_path))
    monkeypatch.setenv("SPARK_DB_PATH", str(db_path))

    import spark.api_server as api

    importlib.reload(api)

    with TestClient(api.app) as c:
        r = c.post("/agent/run", json={"prompt": "print(1)", "candidates": 1})
        assert r.status_code == 200, r.text
        j = r.json()
        assert j["status"] == "queued"
        run_id = j["run_id"]

        st = c.get(f"/agent/status/{run_id}")
        assert st.status_code == 200
        assert st.json()["status"] == "queued"

    # simulate API restart
    importlib.reload(api)

    from spark import worker

    importlib.reload(worker)

    # Process the queued job.
    processed_run_id = worker.process_run_id(run_id, lease_seconds=1)
    assert processed_run_id == run_id

    with TestClient(api.app) as c2:
        st2 = c2.get(f"/agent/status/{run_id}")
        assert st2.status_code == 200
        assert st2.json()["status"] in {"success", "failed", "needs_approval", "policy_blocked", "canceled"}

        hist = c2.get(f"/agent/history/{run_id}")
        assert hist.status_code == 200
        attempts = (hist.json() or {}).get("attempts") or []
        assert len(attempts) >= 1
