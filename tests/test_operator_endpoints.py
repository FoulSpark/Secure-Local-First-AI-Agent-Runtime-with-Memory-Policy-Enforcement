import importlib
import os
import uuid

import pytest
from fastapi.testclient import TestClient


@pytest.fixture()
def mod(monkeypatch, tmp_path):
    monkeypatch.setenv("TESTING", "1")
    monkeypatch.setenv("SPARK_ADMIN_TOKEN", "devtoken123")
    monkeypatch.setenv("ADMIN_TOKEN", "devtoken123")  # compat
    monkeypatch.setenv("MEMORY_ADMIN_TOKEN", "change-me-super-secret")
    monkeypatch.setenv("MEM_BACKEND", "in_memory")
    monkeypatch.setenv("MEM_PROJECT", "spark")

    m = importlib.import_module("spark.api_server")
    m = importlib.reload(m)

    # isolate DB per test
    m.STATE.db_path = str(tmp_path / "spark_test.db")
    with m.db() as conn:
        m.ensure_db_schema(conn)
        conn.commit()

    m._ensure_state_initialized()
    return m


@pytest.fixture()
def client(mod):
    return TestClient(mod.app)


def test_memory_stats_endpoint(client):
    r = client.get("/memory/stats")
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is True
    assert "project" in body
    assert "types" in body
    assert isinstance(body["types"], dict)
    # must include these keys even if count 0 (preferred contract)
    for k in ["rule", "failure", "success"]:
        assert k in body["types"]
        assert "count" in body["types"][k]


def test_memory_health_ok_inmemory(client):
    r = client.get("/memory/health")
    assert r.status_code == 200
    j = r.json()
    assert j["ok"] is True
    assert "memory_backend" in j


def test_memory_remember_normalizes_schema(client):
    md = {"type": "rule", "tags": ["t1"]}
    r = client.post(
        "/memory/remember",
        headers={"X-Admin-Token": "change-me-super-secret"},
        json={"text": "Always print output", "metadata": md},
    )
    assert r.status_code == 200
    mid = r.json()["id"]

    rec = client.get("/memory/recall", params={"q": "Always print", "top_k": 5, "mem_type": "rule"}).json()
    assert rec["ok"] is True
    hit = next((x for x in rec["items"] if x["id"] == mid), rec["items"][0])
    meta = hit["metadata"]

    for k in ["project", "type", "run_id", "status", "tags", "version", "created_ts", "dedupe_key", "active"]:
        assert k in meta
    assert isinstance(meta["tags"], list)
    assert any(str(t).startswith("dedupe:") for t in meta["tags"])


def test_memory_recall_context_has_sections(mod):
    # Use internal helper to ensure structured sections are present.
    mod._memory_remember(run_id="manual:test", text="Rule A", metadata={"type": "rule", "tags": ["x"]})
    mod._memory_remember(run_id="manual:test", text="Failure A", metadata={"type": "failure", "tags": ["x"]})
    mod._memory_remember(run_id="manual:test", text="Success A", metadata={"type": "success", "tags": ["x"], "prompt": "p"})

    txt = mod._memory_recall_context("A", top_k=5, max_chars=800)
    assert "[RULES]" in txt
    assert "[FAILURES]" in txt
    assert "[SUCCESSES]" in txt


def test_capabilities_endpoints_require_admin_token(client):
    # Capabilities are open-by-default in tests/local unless SPARK_CAPABILITIES_REQUIRE_ADMIN=1.
    r = client.post("/capabilities/grant", json={"capability": "fs", "ttl_minutes": 30})
    assert r.status_code == 200
    assert r.json()["ok"] is True

    r = client.post("/capabilities/revoke_all")
    assert r.status_code == 200

    # Monitor endpoints are operator-gated.
    for endpoint in ["/monitor/start", "/monitor/pause", "/monitor/resume", "/panic", "/shutdown"]:
        r = client.post(endpoint)
        assert r.status_code == 401, f"Endpoint {endpoint} should require admin token"

    for endpoint in ["/monitor/start", "/monitor/pause", "/monitor/resume", "/panic", "/shutdown"]:
        r = client.post(endpoint, headers={"X-Admin-Token": "devtoken123"})
        assert r.status_code == 200
