from pathlib import Path
import pytest
from fastapi.testclient import TestClient

import spark.api_server as api
from spark.services.agent_runner import _ensure_attempts_table
from spark import worker


def _init_agent_runs_table(conn):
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


@pytest.fixture()
def client(tmp_path, monkeypatch):
    # Temp DB + workspace
    db_path = tmp_path / "test.db"
    ws_dir = tmp_path / "ws"
    ws_dir.mkdir(parents=True, exist_ok=True)
    _init_db(db_path)

    # Configure STATE for tests
    api.STATE.db_path = str(db_path)
    api.STATE.agent_policy = api.AgentPolicy(workspace_dir=str(ws_dir), timeout_sec=2, max_retries=5)
    api.STATE.codegen = type("DummyCodegen", (), {})()

    # Force deterministic in-memory backend for integration tests.
    monkeypatch.setenv("TESTING", "1")
    monkeypatch.setenv("MEM_BACKEND", "in_memory")
    monkeypatch.setenv("MEM_PROJECT", "spark")
    api._ensure_state_initialized()

    # Ensure capabilities are empty before each test
    with api.connect(api.STATE.db_path) as conn:
        conn.execute("DELETE FROM capability_grants")
        conn.commit()

    # IMPORTANT: context manager triggers lifespan startup/shutdown
    with TestClient(api.app) as c:
        yield c


def test_memory_recall_is_injected_into_codegen_prompt(client, monkeypatch):
    # Arrange: preload memory
    api.STATE.memory.remember(
        run_id="seed",
        text="Always use relative paths. Never use absolute paths.",
        metadata={"type": "rule", "project": "spark", "version": 1},
    )

    seen = {"prompt": None}

    def fake_generate_code(prompt, error=None, previous_code=None):
        seen["prompt"] = prompt
        return "print('ok')"

    monkeypatch.setattr(api, "risk_scan", lambda code: [])
    monkeypatch.setattr(api.STATE.codegen, "generate_code", fake_generate_code)
    monkeypatch.setattr(api, "execute_python", lambda *a, **k: ("ok\n", "", None))

    r = client.post("/agent/run", json={"prompt": "list files safely"})
    assert r.status_code == 200
    run_id = r.json()["run_id"]
    assert r.json()["status"] == "queued"

    worker.process_run_id(run_id, lease_seconds=1)

    st = client.get(f"/agent/status/{run_id}")
    assert st.status_code == 200
    assert st.json()["status"] == "success"

    # Capture prompt after worker run
    assert seen["prompt"] is not None
    assert "PROJECT MEMORY" in seen["prompt"]
    assert "Always use relative paths" in seen["prompt"]


def test_memory_remember_on_success(client, monkeypatch):
    calls = {"n": 0}
    svc = api.STATE.memory
    assert svc is not None

    original_remember = svc.remember

    def remember_spy(*, run_id, text, metadata):
        calls["n"] += 1
        return original_remember(run_id=run_id, text=text, metadata=metadata)

    monkeypatch.setattr(svc, "remember", remember_spy)

    monkeypatch.setattr(api, "risk_scan", lambda code: [])
    monkeypatch.setattr(api.STATE.codegen, "generate_code", lambda *a, **k: "print('ok')")
    monkeypatch.setattr(api, "execute_python", lambda *a, **k: ("ok\n", "", None))

    r = client.post("/agent/run", json={"prompt": "hello"})
    assert r.status_code == 200
    run_id = r.json()["run_id"]
    assert r.json()["status"] == "queued"

    worker.process_run_id(run_id)

    st = client.get(f"/agent/status/{run_id}")
    assert st.status_code == 200
    assert st.json()["status"] == "success"
    assert calls["n"] >= 1


def test_memory_remember_requires_admin_token(client):
    r = client.post("/memory/remember", json={"text": "x", "metadata": {"type": "rule"}})
    assert r.status_code in (401, 403)


def test_memory_remember_and_recall_works(client, monkeypatch):
    # ensure token is what server expects (adjust if you store token in settings)
    monkeypatch.setenv("ADMIN_TOKEN", "change-me-super-secret")

    # NOTE: if your code reads ADMIN_TOKEN only at startup, make sure your test client
    # fixture builds the app AFTER setting env. If not, set it in conftest.py before importing api.

    r = client.post(
        "/memory/remember",
        headers={"X-Admin-Token": "change-me-super-secret"},
        json={
            "text": "Always use relative paths inside WORKSPACE_DIR.",
            "metadata": {"type": "rule", "tags": ["paths"]},
        },
    )
    assert r.status_code == 200
    j = r.json()
    assert j["ok"] is True
    assert j["id"]

    r2 = client.get("/memory/recall", params={"q": "relative paths", "top_k": 5})
    assert r2.status_code == 200
    j2 = r2.json()
    assert j2["ok"] is True
    assert j2["count"] >= 1
    assert any("relative paths" in it["text"].lower() for it in j2["items"])


def test_mem0_backend_fallback_on_missing_key(monkeypatch):
    """
    Smoke test: app starts with MEM_BACKEND=mem0 but no API key -> falls back to in-memory.
    Ensures deployability even without external deps.
    """
    monkeypatch.setenv("MEM_BACKEND", "mem0")
    monkeypatch.delenv("MEM0_API_KEY", raising=False)
    monkeypatch.setenv("MEM_ALLOW_FALLBACK", "1")

    # Reload module so env is applied to default settings.
    import importlib
    import spark.api_server as api_mod
    api_mod = importlib.reload(api_mod)
    api_mod._ensure_state_initialized()

    # Should have fallen back to InMemoryMemoryService
    assert api_mod.STATE.memory is not None
    assert type(api_mod.STATE.memory.backend).__name__ == "InMemoryMemoryService"

    # Should work for basic operations
    mid = api_mod.STATE.memory.remember(run_id="test", text="test memory", metadata={"type": "test"})
    assert mid

    recalled = api_mod.STATE.memory.recall("test", top_k=5)
    assert len(recalled) >= 1
    assert recalled[0].text == "test memory"


@pytest.mark.skipif(api._ci_mode(), reason="Skip external API calls in CI")
def test_mem0_backend_with_fake_key(monkeypatch):
    """
    Smoke test: app starts with MEM_BACKEND=mem0 and a fake API key.
    In CI, this should not actually call external services (guarded by _ci_mode).
    """
    monkeypatch.setenv("MEM_BACKEND", "mem0")
    monkeypatch.setenv("MEM0_API_KEY", "fake-key-for-testing")

    # This should not raise, even with fake key, since _ci_mode prevents instantiation
    try:
        api._ensure_state_initialized()
        # In CI, it should fallback or skip
        if api._ci_mode():
            assert api.STATE.memory is not None  # Should have some backend
    except Exception as e:
        # If external call attempted, that's a bug
        pytest.fail(f"Mem0 backend should not attempt external calls in CI: {e}")