import importlib
import pytest


@pytest.fixture()
def mod(monkeypatch, tmp_path):
    monkeypatch.setenv("TESTING", "1")
    m = importlib.import_module("spark.api_server")
    m = importlib.reload(m)

    m.STATE.db_path = str(tmp_path / "spark_test.db")
    with m.db() as conn:
        m.ensure_db_schema(conn)
        conn.commit()

    m._ensure_state_initialized()
    return m


class _FakeMemoryService:
    """Fake memory service; recall() returns list of items (not dict)."""

    def __init__(self, recall_fn):
        self._recall_fn = recall_fn

    def recall(self, query: str, top_k: int = 5, filters: dict | None = None) -> list:
        return self._recall_fn(query=query, top_k=top_k, filters=filters or {})

    def remember(self, *a, **k):
        pass


def test_recall_context_returns_empty_when_no_items(mod, monkeypatch):
    # Force recall to return nothing regardless of query
    monkeypatch.setattr(
        mod.STATE,
        "memory",
        _FakeMemoryService(lambda **k: []),
    )
    ctx = mod._memory_recall_context("anything", top_k=5, max_chars=500)
    assert ctx == ""


def test_recall_context_section_order(mod, monkeypatch):
    def fake_recall(*, query, top_k, filters):
        # Return 1 item per type based on filters["type"]; context must render rules->failures->successes
        t = (filters or {}).get("type", "")
        if t == "rule":
            return [{"id": "r1", "text": "rule A", "metadata": {"type": "rule"}}]
        if t == "failure":
            return [{"id": "f1", "text": "fail A", "metadata": {"type": "failure"}}]
        if t == "success":
            return [{"id": "s1", "text": "succ A", "metadata": {"type": "success"}}]
        return []

    monkeypatch.setattr(mod.STATE, "memory", _FakeMemoryService(fake_recall))

    ctx = mod._memory_recall_context("x", top_k=5, max_chars=2000)
    assert "PROJECT MEMORY" in ctx
    # must appear in order
    assert ctx.index("[RULES]") < ctx.index("[FAILURES]") < ctx.index("[SUCCESSES]")
    assert "- rule A" in ctx
    assert "- fail A" in ctx
    assert "- succ A" in ctx


def test_memory_recall_get_post_shape_parity(mod, monkeypatch):
    """GET and POST /memory/recall must return same shape: ok, count, items."""
    from fastapi.testclient import TestClient

    client = TestClient(mod.app)

    # With memory configured: both return ok, count, items
    mod.STATE.memory = mod.DedupeMemoryService(mod.InMemoryMemoryService())
    get_resp = client.get("/memory/recall", params={"q": "x", "top_k": 5})
    post_resp = client.post("/memory/recall", json={"query": "x", "top_k": 5})

    assert get_resp.status_code == 200
    assert post_resp.status_code == 200
    g = get_resp.json()
    p = post_resp.json()
    assert set(g.keys()) == {"ok", "count", "items"}
    assert set(p.keys()) == {"ok", "count", "items"}
    assert g["ok"] is True
    assert p["ok"] is True
    assert isinstance(g["items"], list)
    assert isinstance(p["items"], list)

    # With memory missing: both return same shape (ok, count, items; error when ok=False)
    # POST calls _ensure_state_initialized which re-sets memory; avoid that for this test
    monkeypatch.setattr(mod, "_ensure_state_initialized", lambda: None)
    monkeypatch.setattr(mod.STATE, "memory", None)
    get_missing = client.get("/memory/recall", params={"q": "x"})
    post_missing = client.post("/memory/recall", json={"query": "x"})
    gm = get_missing.json()
    pm = post_missing.json()
    for resp in (gm, pm):
        assert "ok" in resp and "count" in resp and "items" in resp
        assert resp["ok"] is False
        assert resp["count"] == 0
        assert resp["items"] == []
