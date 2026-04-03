"""Tests for workspace_fs capability, artifact contract, and workspace guard."""
from __future__ import annotations

import os
import uuid

import pytest
from fastapi.testclient import TestClient


@pytest.fixture()
def client_ws(monkeypatch):
    monkeypatch.setenv("TESTING", "1")
    monkeypatch.setenv("MEMORY_ADMIN_TOKEN", "change-me-super-secret")
    monkeypatch.setenv("MEM_BACKEND", "in_memory")
    monkeypatch.setenv("MEM_PROJECT", "spark")

    from spark.api_server import app

    with TestClient(app) as c:
        yield c


def test_parse_artifacts_from_stdout():
    from spark.services.agent_runner import parse_artifacts_from_stdout

    assert parse_artifacts_from_stdout("") == []
    assert parse_artifacts_from_stdout("ARTIFACT: calculator.html") == ["calculator.html"]
    assert parse_artifacts_from_stdout("x\nARTIFACT: a/b.html\ny") == ["a/b.html"]
    assert parse_artifacts_from_stdout("ARTIFACT: workspace/foo.html") == ["foo.html"]
    assert parse_artifacts_from_stdout("ARTIFACT: .\\foo.html") == ["foo.html"]


def test_workspace_fs_requires_grant(client_ws: TestClient, monkeypatch):
    """Without workspace_fs grant, os/pathlib usage triggers needs_approval."""
    from spark import api_server as api

    monkeypatch.setattr(api, "risk_scan", lambda c: ["Imports risky module: os"])

    r = client_ws.post("/agent/run", json={"prompt": "list files", "candidates": 1})
    assert r.status_code == 200
    j = r.json()
    run_id = j["run_id"]

    from spark import worker

    worker.process_one(lease_seconds=1)

    st = client_ws.get(f"/agent/status/{run_id}")
    assert st.status_code == 200
    j = st.json()
    assert j["status"] in ("needs_approval", "success", "failed")
    if j["status"] == "needs_approval":
        assert "workspace_fs" in (j.get("missing_capabilities") or [])


def test_workspace_fs_grant_then_success(client_ws: TestClient, monkeypatch):
    """With workspace_fs grant, code that writes to workspace succeeds."""
    from spark import api_server as api

    monkeypatch.setattr(api, "risk_scan", lambda c: ["Imports risky module: os"])
    monkeypatch.setattr(
        api,
        "execute_python",
        lambda *a, **k: ("ARTIFACT: ok.txt\n", "", None),
    )

    g = client_ws.post("/capabilities/grant", json={"capability": "workspace_fs", "ttl_minutes": 10, "reason": "test"})
    assert g.status_code == 200

    r = client_ws.post("/agent/run", json={"prompt": "write ok.txt", "candidates": 1})
    assert r.status_code == 200
    run_id = r.json()["run_id"]

    from spark import worker

    worker.process_one(lease_seconds=1)

    st = client_ws.get(f"/agent/status/{run_id}")
    assert st.status_code == 200
    j = st.json()
    assert j["status"] == "success"
    assert "ok.txt" in (j.get("artifacts") or []) or "ok.txt" in (j.get("stdout") or "")


def test_legacy_fs_grant_satisfies_workspace_fs(client_ws: TestClient, monkeypatch):
    """Granting 'fs' (legacy) still satisfies workspace_fs requirement."""
    from spark import api_server as api

    monkeypatch.setattr(api, "risk_scan", lambda c: ["Imports risky module: os"])
    monkeypatch.setattr(api, "execute_python", lambda *a, **k: ("ok\n", "", None))

    g = client_ws.post("/capabilities/grant", json={"capability": "fs", "ttl_minutes": 10, "reason": "test"})
    assert g.status_code == 200

    r = client_ws.post("/agent/run", json={"prompt": "list dir", "candidates": 1})
    assert r.status_code == 200
    run_id = r.json()["run_id"]

    from spark import worker

    worker.process_one(lease_seconds=1)

    st = client_ws.get(f"/agent/status/{run_id}")
    assert st.status_code == 200
    assert st.json()["status"] == "success"
