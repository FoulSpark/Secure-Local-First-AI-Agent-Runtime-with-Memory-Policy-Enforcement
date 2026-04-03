import importlib
import pytest
from fastapi.testclient import TestClient
from spark import worker


@pytest.fixture()
def mod(monkeypatch, tmp_path):
    monkeypatch.setenv("TESTING", "1")
    monkeypatch.setenv("SPARK_ADMIN_TOKEN", "devtoken123")
    monkeypatch.setenv("ADMIN_TOKEN", "devtoken123")  # compat
    monkeypatch.setenv("MEMORY_ADMIN_TOKEN", "change-me-super-secret")

    m = importlib.import_module("spark.api_server")
    m = importlib.reload(m)

    m.STATE.db_path = str(tmp_path / "spark_test.db")
    with m.db() as conn:
        m.ensure_db_schema(conn)
        m._ensure_grants_table(conn)
        conn.commit()

    m._ensure_state_initialized()
    return m


@pytest.fixture()
def client(mod):
    return TestClient(mod.app)


def test_smoke_needs_then_grant_then_success(client):
    hdr = {"X-Spark-Admin-Token": "devtoken123"}

    # revoke everything
    r = client.post("/capabilities/revoke_all", json={})
    assert r.status_code == 200

    code = "from pathlib import Path\nPath('c.txt').write_text('z')\nprint('done')\n"

    # first run should be needs_approval
    r1 = client.post("/agent/run", json={"mode": "code", "prompt": code, "candidates": 1}, headers=hdr)
    assert r1.status_code == 200
    j1 = r1.json()
    assert j1["status"] == "queued"
    run_id = j1["run_id"]

    worker.process_run_id(run_id, lease_seconds=1)

    st1 = client.get(f"/agent/status/{run_id}")
    assert st1.status_code == 200
    sj1 = st1.json()
    assert sj1["status"] == "needs_approval"
    assert "fs" in sj1.get("missing_capabilities", [])

    # grant fs
    r2 = client.post("/capabilities/grant", json={"capability": "fs", "ttl_minutes": 5, "reason": "test"}, headers=hdr)
    assert r2.status_code == 200

    # rerun should succeed
    r3 = client.post("/agent/run", json={"mode": "code", "prompt": code, "candidates": 1}, headers=hdr)
    assert r3.status_code == 200
    j3 = r3.json()
    assert j3["status"] == "queued"
    run_id2 = j3["run_id"]

    worker.process_run_id(run_id2, lease_seconds=1)

    st2 = client.get(f"/agent/status/{run_id2}")
    assert st2.status_code == 200
    sj2 = st2.json()
    assert sj2["status"] == "success"
    assert sj2["stdout"].strip() == "done"
