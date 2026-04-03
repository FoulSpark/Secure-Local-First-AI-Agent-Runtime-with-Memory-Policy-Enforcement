from __future__ import annotations

import os
from pathlib import Path
import uuid
import time

import pytest
from fastapi.testclient import TestClient

from spark import api_server as api


pytestmark = pytest.mark.skipif(
    (not os.getenv("MEM0_API_KEY"))
    or ((os.getenv("MEM0_PARITY") or os.getenv("ALLOW_MEM0_IN_TESTS") or "").strip().lower() not in {"1", "true", "yes", "on"}),
    reason="Mem0 parity tests are opt-in (set MEM0_API_KEY and MEM0_PARITY=1)",
)


@pytest.fixture
def mem0_client(tmp_path: Path, monkeypatch):

    # Deterministic local env
    monkeypatch.setenv("TESTING", "1")
    monkeypatch.setenv("GEMINI_API_KEY", "DUMMY_TEST_KEY")

    monkeypatch.setenv("DB_PATH", str(tmp_path / "mem0_test.db"))
    monkeypatch.setenv("WORKSPACE_DIR", str(tmp_path / "workspace"))
    os.makedirs(tmp_path / "workspace", exist_ok=True)

    # Mem0 backend
    monkeypatch.setenv("MEM_BACKEND", "mem0")
    monkeypatch.setenv("MEM_PROJECT", "spark-mem0-test")

    # Required secrets for mem0 backend
    monkeypatch.setenv("MEM0_API_KEY", os.getenv("MEM0_API_KEY", ""))

    # Optional base URL if you use it
    if os.getenv("MEM0_BASE_URL"):
        monkeypatch.setenv("MEM0_BASE_URL", os.getenv("MEM0_BASE_URL", ""))

    # Operator token
    monkeypatch.setenv("MEMORY_ADMIN_TOKEN", "change-me-super-secret")

    # IMPORTANT: create client with lifespan so settings load with mem0 backend
    try:
        with TestClient(api.app) as c:
            yield c
    except Exception as e:
        # Skip cleanly in offline/unreachable environments.
        try:
            from mem0.exceptions import NetworkError  # type: ignore

            if isinstance(e, NetworkError):
                pytest.skip(f"Mem0 unreachable in this environment: {e}")
        except Exception:
            pass

        msg = str(e).lower()
        if (
            ("getaddrinfo failed" in msg)
            or ("name resolution" in msg)
            or ("nodename nor servname" in msg)
            or ("connecterror" in msg)
            or ("connection failed" in msg)
        ):
            pytest.skip(f"Mem0 unreachable in this environment: {e}")
        raise


def _remember(client: TestClient, text: str, md: dict, token: str = "change-me-super-secret"):
    r = client.post(
        "/memory/remember",
        headers={"X-Admin-Token": token},
        json={"text": text, "metadata": md},
    )
    assert r.status_code == 200, r.text
    return r.json()


def _recall(client: TestClient, **params):
    r = client.get("/memory/recall", params=params)
    assert r.status_code == 200, r.text
    return r.json()


def test_mem0_filters_type_and_tag(mem0_client: TestClient):
    _remember(mem0_client, "Rule about paths", {"type": "rule", "tags": ["paths"]})
    _remember(mem0_client, "Failure about sandbox", {"type": "failure", "tags": ["sandbox"]})
    _remember(mem0_client, "Success about print", {"type": "success", "tags": ["success"]})

    # type + tag filter
    j = _recall(mem0_client, q="paths", mem_type="rule", tag="paths", top_k=10)
    assert j["ok"] is True
    assert j["count"] >= 1
    assert any(it["metadata"].get("type") == "rule" for it in j["items"])

    # tag filter only (should still work)
    deadline = time.time() + 60.0
    j2 = {"ok": True, "items": [], "count": 0}
    while time.time() < deadline:
        j2 = _recall(mem0_client, q="sandbox", mem_type="failure", tag="sandbox", top_k=10)
        assert j2["ok"] is True
        if j2.get("count", 0) >= 1 and any("sandbox" in (it["metadata"].get("tags") or []) for it in j2["items"]):
            return
        time.sleep(5.0)

    pytest.skip("Mem0 did not return the sandbox-tagged failure within 60s (indexing/search delay)")


def test_mem0_project_filter_mismatch_returns_empty(mem0_client: TestClient):
    _remember(mem0_client, "Rule about relative paths", {"type": "rule", "tags": ["paths"]})

    # Ask for a different project -> should return empty due to service parity check
    j = _recall(mem0_client, q="paths", project="some-other-project", mem_type="rule", top_k=10)
    assert j["ok"] is True
    assert j["count"] == 0


def test_mem0_dedupe_rule_exact_text(mem0_client: TestClient):
    # This assumes your STATE.memory is wrapped with DedupeMemoryService.
    token = uuid.uuid4().hex
    text = f"Always use relative paths token={token}"
    _remember(mem0_client, text, {"type": "rule", "tags": ["paths"]})
    _remember(mem0_client, text, {"type": "rule", "tags": ["paths"]})

    deadline = time.time() + 60.0
    j = {"ok": True, "items": []}
    while time.time() < deadline:
        j = _recall(mem0_client, q=f"token={token}", mem_type="rule", tag="paths", top_k=20)
        assert j["ok"] is True
        texts = [it["text"] for it in j["items"]]
        if text in texts:
            # Strong check: should be deduped down to 1
            assert texts.count(text) == 1
            return
        time.sleep(5.0)

    pytest.skip("Mem0 did not return the tokenized memory within 60s (indexing/search delay)")