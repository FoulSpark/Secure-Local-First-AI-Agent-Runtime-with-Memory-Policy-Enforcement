from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import spark.api_server as api
from spark import worker
from spark.services.agent_runner import _ensure_attempts_table


def _init_agent_runs_table(conn):
    # Minimal schema matching _save_run() in agent_runner.py
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS agent_runs (
          run_id TEXT PRIMARY KEY,
          created_ts TEXT NOT NULL,
          status TEXT NOT NULL,
          attempt INTEGER NOT NULL DEFAULT 0,
          cwd TEXT NOT NULL DEFAULT '',
          prompt TEXT NOT NULL,
          code TEXT NOT NULL DEFAULT '',
          warnings TEXT NOT NULL DEFAULT '[]',
          approvals TEXT NOT NULL DEFAULT '{}',
          stdout TEXT NOT NULL DEFAULT '',
          stderr TEXT NOT NULL DEFAULT '',
          error TEXT NOT NULL DEFAULT ''
        );
        """
    )
    conn.commit()


def _init_db(db_path: Path):
    with api.connect(str(db_path)) as conn:
        api._ensure_grants_table(conn)
        _ensure_attempts_table(conn)
        _init_agent_runs_table(conn)
        conn.commit()


def _drain(max_jobs: int = 50) -> int:
    n = 0
    while n < max_jobs:
        rid = worker.process_one(lease_seconds=1)
        if rid is None:
            break
        n += 1
    return n


@pytest.fixture()
def client(tmp_path):
    # Temp DB + workspace
    db_path = tmp_path / "test.db"
    ws_dir = tmp_path / "ws"
    ws_dir.mkdir(parents=True, exist_ok=True)
    _init_db(db_path)

    # Configure STATE for tests
    api.STATE.db_path = str(db_path)
    api.STATE.agent_policy = api.AgentPolicy(workspace_dir=str(ws_dir), timeout_sec=2, max_retries=5)

    class DummyCodegen:
        def generate_code(self, prompt, error=None, previous_code=None):
            return "print('stub')"

    api.STATE.codegen = DummyCodegen()

    # Ensure capabilities are empty before each test
    with api.connect(api.STATE.db_path) as conn:
        conn.execute("DELETE FROM capability_grants")
        conn.commit()

    return TestClient(api.app)


def test_A_attempt_persistence_two_attempts(client, monkeypatch):
    # Codegen: return "no print" first, then "print ok"
    calls = {"n": 0}

    def fake_generate_code(prompt, error=None, previous_code=None):
        calls["n"] += 1
        return "x = 1" if calls["n"] == 1 else "print('ok')"

    # risk scan: safe
    monkeypatch.setattr(api, "risk_scan", lambda code: [])

    # execute_python: first produces empty stdout -> triggers retry; second succeeds
    exec_calls = {"n": 0}

    def fake_execute_python(policy, run_id, code, allow_imports, cwd=None):
        exec_calls["n"] += 1
        if exec_calls["n"] == 1:
            return "", "", None
        return "ok\n", "", None

    monkeypatch.setattr(api.STATE.codegen, "generate_code", fake_generate_code)
    monkeypatch.setattr(api, "execute_python", fake_execute_python)

    r = client.post("/agent/run", json={"prompt": "do something"})
    assert r.status_code == 200
    j = r.json()
    assert j["status"] == "queued"
    rid = j["run_id"]

    _drain()

    s = client.get(f"/agent/status/{rid}")
    assert s.status_code == 200
    sj = s.json()
    assert sj["status"] == "success"
    assert sj["attempt"] == 2
    h = client.get(f"/agent/history/{rid}")
    assert h.status_code == 200
    attempts = h.json()["attempts"]
    assert [a["attempt"] for a in attempts] == [1, 2]
    assert attempts[0]["status"] == "failed"
    assert attempts[1]["status"] == "success"


def test_B_cwd_persistence(client, monkeypatch):
    # Create subdir to act as cwd
    sub = Path(api.STATE.agent_policy.workspace_dir) / "projects" / "spark_v2_phase1"
    sub.mkdir(parents=True, exist_ok=True)

    monkeypatch.setattr(api, "risk_scan", lambda code: ["Imports risky module: os"])

    # Grant fs directly in DB (avoid calling endpoint)
    with api.connect(api.STATE.db_path) as conn:
        api._grant_capability(conn, "fs", 10, reason="test")
        conn.commit()

    monkeypatch.setattr(
        api.STATE.codegen,
        "generate_code",
        lambda *args, **kwargs: "import os\nprint(os.listdir('.'))",
    )

    # Stub execute_python to confirm cwd passed through
    def fake_execute_python(policy, run_id, code, allow_imports, cwd=None):
        assert cwd == "projects/spark_v2_phase1"
        return "['a', 'b']\n", "", None

    monkeypatch.setattr(api, "execute_python", fake_execute_python)

    r = client.post("/agent/run", json={"prompt": "list", "cwd": "projects/spark_v2_phase1"})
    assert r.status_code == 200
    j = r.json()
    assert j["status"] == "queued"
    rid = j["run_id"]

    _drain()

    s = client.get(f"/agent/status/{rid}")
    assert s.status_code == 200
    sj = s.json()
    assert sj["status"] == "success"
    assert sj["cwd"] == "projects/spark_v2_phase1"
    h = client.get(f"/agent/history/{rid}")
    attempts = h.json()["attempts"]
    assert attempts[-1]["cwd"] == "projects/spark_v2_phase1"


def test_C_needs_approval_attempt_number_persists(client, monkeypatch):
    # No grants
    monkeypatch.setattr(api, "risk_scan", lambda code: ["Imports risky module: os"])
    monkeypatch.setattr(
        api.STATE.codegen,
        "generate_code",
        lambda *args, **kwargs: "import os\nprint(os.listdir('.'))",
    )

    r = client.post("/agent/run", json={"prompt": "os list"})
    assert r.status_code == 200
    j = r.json()
    assert j["status"] == "queued"
    rid = j["run_id"]

    _drain()

    s = client.get(f"/agent/status/{rid}")
    assert s.status_code == 200
    sj = s.json()
    assert sj["run_id"] == rid
    assert sj["status"] == "needs_approval"
    assert sj["attempt"] == 1
    assert "fs" in sj.get("missing_capabilities", [])

    h = client.get(f"/agent/history/{rid}")
    assert h.status_code == 200
    attempts = h.json()["attempts"]
    assert len(attempts) == 1
    assert attempts[0]["attempt"] == 1
    assert attempts[0]["status"] == "needs_approval"


def test_D_rerun_works_after_grant(client, monkeypatch):
    # needs approval first
    monkeypatch.setattr(api, "risk_scan", lambda code: ["Imports risky module: os"])
    monkeypatch.setattr(
        api.STATE.codegen,
        "generate_code",
        lambda *args, **kwargs: "import os\nprint(['x'])",
    )

    # Should not execute in needs_approval path
    monkeypatch.setattr(api, "execute_python", lambda *args, **kwargs: ("SHOULD_NOT_RUN", "", None))

    r = client.post("/agent/run", json={"prompt": "os list"})
    assert r.status_code == 200
    j = r.json()
    rid = j["run_id"]

    _drain()

    s = client.get(f"/agent/status/{rid}")
    assert s.status_code == 200
    assert s.json()["status"] == "needs_approval"

    # Grant fs via endpoint (exercise grant path)
    g = client.post("/capabilities/grant", json={"capability": "fs", "ttl_minutes": 10, "reason": "test"})
    assert g.status_code == 200
    assert g.json()["ok"] is True

    # Now rerun should execute and create attempt 2
    def fake_execute_python(policy, run_id, code, allow_imports, cwd=None):
        return "OK\n", "", None

    monkeypatch.setattr(api, "execute_python", fake_execute_python)

    rr = client.post(f"/agent/rerun/{rid}")
    assert rr.status_code == 200
    rj = rr.json()
    assert rj["status"] == "success"
    assert rj["attempt"] == 2

    h = client.get(f"/agent/history/{rid}")
    attempts = h.json()["attempts"]
    assert [a["attempt"] for a in attempts] == [1, 2]
    assert attempts[0]["status"] == "needs_approval"
    assert attempts[1]["status"] == "success"

    
def test_E_status_endpoint_reflects_needs_approval(client, monkeypatch):
    monkeypatch.setattr(api, "risk_scan", lambda code: ["Imports risky module: os"])
    monkeypatch.setattr(
        api.STATE.codegen,
        "generate_code",
        lambda *args, **kwargs: "import os\nprint(os.listdir('.'))",
    )

    r = client.post("/agent/run", json={"prompt": "os list"})
    assert r.status_code == 200
    j = r.json()
    rid = j["run_id"]

    _drain()

    s = client.get(f"/agent/status/{rid}")
    assert s.status_code == 200
    sj = s.json()
    assert sj["run_id"] == rid
    assert sj["status"] == "needs_approval"
    assert sj["attempt"] == 1


def test_F_status_endpoint_updates_after_rerun(client, monkeypatch):
    # First run needs approval
    monkeypatch.setattr(api, "risk_scan", lambda code: ["Imports risky module: os"])
    monkeypatch.setattr(
        api.STATE.codegen,
        "generate_code",
        lambda *args, **kwargs: "import os\nprint(['x'])",
    )
    monkeypatch.setattr(api, "execute_python", lambda *args, **kwargs: ("SHOULD_NOT_RUN", "", None))

    r = client.post("/agent/run", json={"prompt": "os list"})
    assert r.status_code == 200
    j = r.json()
    rid = j["run_id"]

    _drain()

    s = client.get(f"/agent/status/{rid}")
    assert s.status_code == 200
    assert s.json()["status"] == "needs_approval"

    # Grant fs
    g = client.post("/capabilities/grant", json={"capability": "fs", "ttl_minutes": 10, "reason": "test"})
    assert g.status_code == 200
    assert g.json()["ok"] is True

    # Rerun executes
    monkeypatch.setattr(api, "execute_python", lambda *args, **kwargs: ("OK\n", "", None))
    rr = client.post(f"/agent/rerun/{rid}")
    assert rr.status_code == 200
    rj = rr.json()
    assert rj["status"] == "success"
    assert rj["attempt"] == 2

    # Status should now show success + attempt 2
    s = client.get(f"/agent/status/{rid}")
    assert s.status_code == 200
    sj = s.json()
    assert sj["status"] == "success"
    assert sj["attempt"] == 2

def test_E_agent_needs_endpoint_reports_missing_caps(client, monkeypatch):
    monkeypatch.setattr(api, "risk_scan", lambda code: ["Imports risky module: os"])
    monkeypatch.setattr(
        api.STATE.codegen,
        "generate_code",
        lambda *args, **kwargs: "import os\nprint(os.listdir('.'))",
    )

    r = client.post("/agent/run", json={"prompt": "os list"})
    assert r.status_code == 200
    j = r.json()
    rid = j["run_id"]

    _drain()

    needs = client.get(f"/agent/needs/{rid}")
    assert needs.status_code == 200
    nj = needs.json()
    assert nj["run_id"] == rid
    assert nj["policy_block"] is False
    assert nj["needs"]["fs"] is True
    assert "fs" in nj["missing_capabilities"]


def test_F_rerun_last_needs_works(client, monkeypatch):
    # Create a needs_approval run
    monkeypatch.setattr(api, "risk_scan", lambda code: ["Imports risky module: os"])
    monkeypatch.setattr(
        api.STATE.codegen,
        "generate_code",
        lambda *args, **kwargs: "import os\nprint(['x'])",
    )

    # Make sure agent/run doesn't execute in needs_approval path
    monkeypatch.setattr(api, "execute_python", lambda *args, **kwargs: ("NOPE", "", None))

    r = client.post("/agent/run", json={"prompt": "os list"})
    assert r.status_code == 200
    j = r.json()

    _drain()

    # Grant fs
    g = client.post("/capabilities/grant", json={"capability": "fs", "ttl_minutes": 10, "reason": "test"})
    assert g.status_code == 200
    assert g.json()["ok"] is True

    # Now rerun_last_needs should execute
    monkeypatch.setattr(api, "execute_python", lambda *args, **kwargs: ("OK\n", "", None))

    rr = client.post("/agent/rerun_last_needs")
    assert rr.status_code == 200
    rj = rr.json()
    assert rj["status"] == "success"
    assert rj["attempt"] == 2

    rid = rj["run_id"]
    h = client.get(f"/agent/history/{rid}")
    assert h.status_code == 200
    attempts = h.json()["attempts"]
    assert [a["attempt"] for a in attempts] == [1, 2]
    assert attempts[0]["status"] == "needs_approval"
    assert attempts[1]["status"] == "success"
