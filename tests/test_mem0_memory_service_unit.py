import os
import types
import pytest

from tests._import_mem0_service import import_mem0_service, import_mem0_helpers
Mem0MemoryService = import_mem0_service()
helpers = import_mem0_helpers()
_to_categories = helpers._to_categories
_hydrate_md_from_categories = helpers._hydrate_md_from_categories


class FakeMem0Client:
    def __init__(self):
        self.add_calls = []
        self.search_calls = []
        self.delete_calls = []
        self.get_all_calls = []

    def add(self, **kwargs):
        self.add_calls.append(kwargs)
        # v2-style list response
        return [{"id": "mem0_real_id_123"}]

    def search(self, *args, **kwargs):
        self.search_calls.append((args, kwargs))
        # Return list (v2 typical) of dicts
        return [
            {
                "id": "mem0_real_id_123",
                "text": "Always use relative paths inside WORKSPACE_DIR.",
                "metadata": {"type": "rule", "tags": ["paths"], "run_id": "manual:abc", "project": "spark"},
                "categories": ["rule", "paths"],
                "created_at": "2026-02-23T00:00:00Z",
            }
        ]

    def get_all(self, *args, **kwargs):
        self.get_all_calls.append((args, kwargs))
        return [
            {
                "id": "mem0_real_id_123",
                "text": "Always use relative paths inside WORKSPACE_DIR.",
                "metadata": {"type": "rule", "tags": ["paths"], "run_id": "manual:abc", "project": "spark"},
                "categories": ["rule", "paths"],
                "created_at": "2026-02-23T00:00:00Z",
            }
        ]

    def delete(self, *args, **kwargs):
        self.delete_calls.append((args, kwargs))
        return {"ok": True}


def _mk_service(monkeypatch, *, project="spark"):
    # Force parity for tests
    monkeypatch.setenv("TESTING", "1")
    monkeypatch.setenv("MEM0_PARITY", "1")

    # Mock MemoryClient before instantiation to prevent real API key validation
    def fake_init(self, *args, **kwargs):
        pass
    
    import mem0
    monkeypatch.setattr(mem0.MemoryClient, "__init__", fake_init)

    svc = Mem0MemoryService(api_key="dummy", project=project)
    svc.client = FakeMem0Client()  # inject fake
    return svc


def test_to_categories_type_and_tags_deduped():
    md = {"type": "rule", "tags": ["paths", "paths", "security"]}
    cats = _to_categories(md)
    assert cats == ["rule", "paths", "security"]


def test_hydrate_md_from_categories_restores_type_and_tags():
    md_in = {}  # simulate mem0 dropping metadata list fields
    cats_in = ["rule", "paths", "security"]
    md = _hydrate_md_from_categories(md_in, cats_in)
    assert md["type"] == "rule"
    assert "paths" in md["tags"]
    assert "security" in md["tags"]


def test_remember_returns_real_mem0_id(monkeypatch):
    svc = _mk_service(monkeypatch)
    mid = svc.remember(run_id="manual:abc", text="hello", metadata={"type": "rule", "tags": ["paths"]})
    assert mid == "mem0_real_id_123"
    assert len(svc.client.add_calls) == 1
    payload = svc.client.add_calls[0]
    assert payload["user_id"] == "spark"
    assert payload["run_id"] == "manual:abc"
    assert payload["infer"] is False
    assert "categories" in payload
    assert "metadata" in payload


def test_search_allows_blank_query_via_get_all(monkeypatch):
    svc = _mk_service(monkeypatch)

    # Blank query should now call get_all instead of raising ValueError
    # Fix: recall uses top_k, not limit
    out = svc.recall("   ", top_k=5)
    
    assert len(svc.client.get_all_calls) == 1
    assert svc.client.get_all_calls[0][1]["filters"]["user_id"] == "spark"
    assert len(out) == 1
    assert out[0].id == "mem0_real_id_123"


def test_recall_filters_type_tag_run_id(monkeypatch):
    svc = _mk_service(monkeypatch)

    # Should match
    out = svc.recall(
        "relative paths",
        top_k=5,
        filters={"type": "rule", "tag": "paths", "run_id": "manual:abc", "project": "spark"},
    )
    assert len(out) == 1
    assert out[0].metadata["type"] == "rule"

    # Wrong type -> empty
    out2 = svc.recall("relative paths", top_k=5, filters={"type": "failure"})
    assert out2 == []

    # Wrong tag -> empty
    out3 = svc.recall("relative paths", top_k=5, filters={"tag": "not-a-tag"})
    assert out3 == []


def test_recall_mismatched_project_returns_empty(monkeypatch):
    svc = _mk_service(monkeypatch, project="spark")
    out = svc.recall("x", top_k=5, filters={"project": "other"})
    assert out == []