from __future__ import annotations

import importlib
import os

import pytest
from fastapi.testclient import TestClient


@pytest.fixture()
def mod(monkeypatch, tmp_path):
    monkeypatch.setenv("TESTING", "1")
    monkeypatch.setenv("MEM_BACKEND", "in_memory")
    monkeypatch.setenv("MEM_PROJECT", "spark")
    monkeypatch.setenv("MEMORY_ADMIN_TOKEN", "change-me-super-secret")
    monkeypatch.setenv("SPARK_ADMIN_TOKEN", "devtoken123")
    monkeypatch.setenv("ADMIN_TOKEN", "devtoken123")

    m = importlib.import_module("spark.api_server")
    m = importlib.reload(m)

    m.STATE.db_path = str(tmp_path / "spark_test.db")
    with m.db() as conn:
        m.ensure_db_schema(conn)
        m._ensure_memory_review_queue_table(conn)
        conn.commit()

    m._ensure_state_initialized()
    return m


@pytest.fixture()
def client(mod):
    return TestClient(mod.app)


def test_memory_review_list_requires_admin(client):
    r = client.get("/memory/review")
    assert r.status_code in (401, 403)

    r = client.get("/memory/review", headers={"X-Admin-Token": "change-me-super-secret"})
    assert r.status_code == 200
    assert r.json()["ok"] is True


def test_memory_review_approve_and_reject_flow(mod, client):
    q1 = mod._review_enqueue(
        project="spark",
        mem_type="rule",
        run_id="r1",
        text="Always print output",
        metadata={"type": "rule", "project": "spark", "run_id": "r1", "tags": ["auto_learn"]},
        score=123,
        reason="test",
    )

    # Enqueue should store normalized metadata_json (don't trust caller blindly)
    it = next((x for x in mod._review_get_items([q1]) if x.get("id") == q1), None)
    assert it is not None
    md = it.get("metadata") or {}
    for k in ["project", "type", "run_id", "status", "tags", "version", "created_ts", "dedupe_key", "active"]:
        assert k in md
    assert isinstance(md.get("tags"), list)
    assert any(str(t).startswith("dedupe:") for t in md.get("tags") or [])

    r = client.post(
        "/memory/review/approve",
        headers={"X-Admin-Token": "change-me-super-secret"},
        json={"ids": [q1]},
    )
    assert r.status_code == 200
    j = r.json()
    assert j["ok"] is True
    assert j["approved"] == 1
    assert j["failed"] == 0
    mid = j["results"][0]["memory_id"]

    # approving should write to index
    idx = mod._memory_index_get(mid)
    assert idx is not None
    assert idx["project"] == "spark"
    assert idx["type"] == "rule"

    # approving again should fail as not_pending
    r = client.post(
        "/memory/review/approve",
        headers={"X-Admin-Token": "change-me-super-secret"},
        json={"ids": [q1]},
    )
    assert r.status_code == 200
    j2 = r.json()
    assert j2["approved"] == 0
    assert j2["failed"] == 1
    assert j2["results"][0]["error"] == "not_pending"

    q2 = mod._review_enqueue(
        project="spark",
        mem_type="failure",
        run_id="r2",
        text="IMPORTANT_SIGNAL: kind=EMPTY_OUTPUT ...",
        metadata={"type": "failure", "project": "spark", "run_id": "r2", "tags": ["auto_learn"]},
        score=50,
        reason="test",
    )

    r = client.post(
        "/memory/review/reject",
        headers={"X-Admin-Token": "change-me-super-secret"},
        json={"ids": [q2], "reason": "operator_reject"},
    )
    assert r.status_code == 200
    j = r.json()
    assert j["ok"] is True
    assert j["rejected"] == 1

    pending = client.get("/memory/review", headers={"X-Admin-Token": "change-me-super-secret"}).json()
    assert pending["ok"] is True
    assert all(it["id"] != q2 for it in pending["items"])


def test_memory_index_preview_and_include_text(mod, client):
    mid = mod._memory_remember(run_id="r3", text="abcdef" * 50, metadata={"type": "rule", "project": "spark", "tags": ["t"]}, source="test")
    assert mid

    r = client.get(
        "/memory/index",
        headers={"X-Admin-Token": "change-me-super-secret"},
        params={"preview_chars": 10},
    )
    assert r.status_code == 200
    j = r.json()
    assert j["ok"] is True
    item = next((x for x in j["items"] if x["id"] == mid), None)
    assert item is not None
    assert "text_preview" in item
    assert item["text_preview"] == ("abcdef" * 50)[:10]
    assert "text" not in item

    r = client.get(
        "/memory/index",
        headers={"X-Admin-Token": "change-me-super-secret"},
        params={"include_text": 1, "preview_chars": 10},
    )
    assert r.status_code == 200
    j = r.json()
    item = next((x for x in j["items"] if x["id"] == mid), None)
    assert item is not None
    assert item["text_preview"] == ("abcdef" * 50)[:10]
    assert item["text"] == ("abcdef" * 50)


def test_memory_forget_deletes_index(mod, client):
    mid = mod._memory_remember(run_id="r4", text="Forget me", metadata={"type": "rule", "project": "spark", "tags": ["t"]}, source="test")
    assert mid
    assert mod._memory_index_get(mid) is not None

    r = client.post(
        "/memory/forget",
        headers={"X-Admin-Token": "change-me-super-secret"},
        json={"id": mid},
    )
    assert r.status_code == 200
    j = r.json()
    assert j["ok"] is True

    assert mod._memory_index_get(mid) is None


def test_memory_index_preview_chars_upper_bound_rejected(client):
    r = client.get(
        "/memory/index",
        headers={"X-Admin-Token": "change-me-super-secret"},
        params={"preview_chars": 1000000},
    )
    assert r.status_code == 422
