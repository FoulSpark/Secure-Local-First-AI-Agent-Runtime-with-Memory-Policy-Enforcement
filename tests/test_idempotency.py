import os
import importlib

from fastapi.testclient import TestClient


def test_idempotency_key_reuses_same_run_id(tmp_path, monkeypatch):
    monkeypatch.setenv("TESTING", "1")
    monkeypatch.setenv("MEMORY_ADMIN_TOKEN", "change-me-super-secret")
    monkeypatch.setenv("MEM_BACKEND", "in_memory")
    monkeypatch.setenv("MEM_PROJECT", "spark")

    db_path = tmp_path / "idempotency.db"
    monkeypatch.setenv("DB_PATH", str(db_path))
    monkeypatch.setenv("SPARK_DB_PATH", str(db_path))

    import spark.api_server as api
    importlib.reload(api)

    with TestClient(api.app) as c:
        h = {"Idempotency-Key": "abc-123"}
        r1 = c.post("/agent/run", headers=h, json={"prompt": "print(1)", "candidates": 1})
        assert r1.status_code == 200, r1.text
        j1 = r1.json()
        assert j1["status"] == "queued"

        r2 = c.post("/agent/run", headers=h, json={"prompt": "print(2)", "candidates": 1})
        assert r2.status_code == 200, r2.text
        j2 = r2.json()

        assert j2["run_id"] == j1["run_id"]
        assert j2["status"] in {"queued", "running", "success", "failed", "needs", "blocked", "canceled"}
