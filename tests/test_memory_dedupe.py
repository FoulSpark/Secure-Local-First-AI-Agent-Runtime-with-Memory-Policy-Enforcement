from __future__ import annotations

from fastapi.testclient import TestClient


def _remember(client: TestClient, text: str, md: dict, token: str = "change-me-super-secret"):
    return client.post(
        "/memory/remember",
        headers={"X-Admin-Token": token},
        json={"text": text, "metadata": md},
    )


def _recall(client: TestClient, **params):
    return client.get("/memory/recall", params=params)


def test_dedupe_rule_exact_text(client: TestClient):
    # Same rule text twice should dedupe into one record
    r1 = _remember(client, "Always use relative paths", {"type": "rule", "tags": ["paths"]})
    assert r1.status_code == 200
    r2 = _remember(client, "Always use relative paths", {"type": "rule", "tags": ["paths"]})
    assert r2.status_code == 200

    j = _recall(client, q="", mem_type="rule", tag="paths", top_k=20).json()
    assert j["ok"] is True
    assert j["count"] == 1
    assert j["items"][0]["text"] == "Always use relative paths"


def test_dedupe_failure_signature(client: TestClient):
    # Same (error_kind + warnings signature) should dedupe
    md = {
        "type": "failure",
        "tags": ["sandbox"],
        "error_kind": "POLICY_VIOLATION",
        "warnings": ["FS_ABSOLUTE_PATH", "IMPORT_OS"],
    }

    r1 = _remember(client, "Sandbox blocked execution", md)
    assert r1.status_code == 200
    r2 = _remember(client, "Sandbox blocked execution (again)", md)
    assert r2.status_code == 200

    j = _recall(client, q="", mem_type="failure", tag="sandbox", top_k=20).json()
    assert j["ok"] is True
    assert j["count"] == 1
    assert j["items"][0]["metadata"]["error_kind"] == "POLICY_VIOLATION"


def test_dedupe_success_by_prompt_window(client: TestClient):
    # Success dedupe is based on "prompt" within the configured window.
    md = {"type": "success", "tags": ["success"], "prompt": "print(123)"}

    r1 = _remember(client, "Success A", md)
    assert r1.status_code == 200
    r2 = _remember(client, "Success B (same prompt)", md)
    assert r2.status_code == 200

    j = _recall(client, q="", mem_type="success", tag="success", top_k=20).json()
    assert j["ok"] is True
    assert j["count"] == 1
    assert j["items"][0]["metadata"]["prompt"] == "print(123)"


def test_dedupe_tag_is_stable_and_recallable(client: TestClient):
    # Deterministic dedupe should attach a stable dedupe:<hash> tag and allow pre-check recall.
    md = {"type": "failure", "tags": ["sandbox"], "error_kind": "POLICY_VIOLATION", "warnings": ["A"]}

    r1 = _remember(client, "Sandbox blocked execution", md)
    assert r1.status_code == 200

    rec = _recall(client, q="Sandbox blocked", mem_type="failure", tag="sandbox", top_k=5).json()
    assert rec["ok"] is True
    assert rec["count"] >= 1
    dkey = rec["items"][0]["metadata"].get("dedupe_key")
    assert isinstance(dkey, str) and dkey

    # Recall by deterministic tag must find it.
    rec2 = _recall(client, q="", tag=f"dedupe:{dkey}", top_k=5).json()
    assert rec2["ok"] is True
    assert rec2["count"] >= 1

    # Remembering the exact same text again should return same record (no growth).
    r2 = _remember(client, "Sandbox blocked execution", md)
    assert r2.status_code == 200
    rec3 = _recall(client, q="", tag=f"dedupe:{dkey}", top_k=10).json()
    assert rec3["ok"] is True
    assert rec3["count"] == 1
