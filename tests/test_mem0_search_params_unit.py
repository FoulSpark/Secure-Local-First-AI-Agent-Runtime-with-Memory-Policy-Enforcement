import pytest
from tests._import_mem0_service import import_mem0_service

Mem0MemoryService = import_mem0_service()


def _stub_mem0_client_init(monkeypatch):
    import mem0.client.main

    def fake_init(self, *args, **kwargs):
        self.add = lambda *a, **k: None
        self.search = lambda *a, **k: None

    monkeypatch.setattr(mem0.client.main.MemoryClient, "__init__", fake_init)

class FakeClient:
    def __init__(self):
        self.calls = []

    def search(self, *args, **kwargs):
        self.calls.append((args, kwargs))
        return []


def test_probe_query_forces_keyword_and_filter(monkeypatch):
    monkeypatch.setenv("TESTING", "1")
    monkeypatch.setenv("MEM0_PARITY", "1")

    _stub_mem0_client_init(monkeypatch)

    svc = Mem0MemoryService(api_key="x", project="spark")
    svc.client = FakeClient()

    svc.recall("token=abc123", top_k=5, filters={"project": "spark"})

    assert svc.client.calls, "expected search to be called"
    _, kwargs = svc.client.calls[0]

    assert kwargs["version"] == "v2"
    assert kwargs["filter_memories"] is True
    assert kwargs["keyword_search"] is True
    assert kwargs["threshold"] == 0.0


def test_normal_query_still_scopes_filters(monkeypatch):
    monkeypatch.setenv("TESTING", "1")
    monkeypatch.setenv("MEM0_PARITY", "1")

    _stub_mem0_client_init(monkeypatch)

    svc = Mem0MemoryService(api_key="x", project="spark")
    svc.client = FakeClient()

    svc.recall("relative paths", top_k=5, filters={"project": "spark"})

    assert svc.client.calls, "expected search to be called"
    _, kwargs = svc.client.calls[0]

    assert kwargs["version"] == "v2"
    assert kwargs["filter_memories"] is True
    # keyword_search/threshold may be absent or default for normal queries
