def test_memory_remember_requires_token(client):
    r = client.post("/memory/remember", json={"text": "x", "metadata": {"type": "rule"}})
    assert r.status_code in (403, 503)

def test_memory_remember_wrong_token_403(client):
    r = client.post(
        "/memory/remember",
        headers={"X-Admin-Token": "wrong"},
        json={"text": "Always use relative paths", "metadata": {"type": "rule"}},
    )
    assert r.status_code == 403

def test_memory_remember_correct_token_200(client):
    r = client.post(
        "/memory/remember",
        headers={"X-Admin-Token": "change-me-super-secret"},
        json={"text": "Always use relative paths", "metadata": {"type": "rule", "tags": ["paths"]}},
    )
    assert r.status_code == 200
    j = r.json()
    assert j["ok"] is True
def test_memory_recall_filters_type_and_tag(client):
    token = "change-me-super-secret"

    client.post(
        "/memory/remember",
        headers={"X-Admin-Token": token},
        json={"text": "Rule A", "metadata": {"type": "rule", "tags": ["paths"]}},
    )
    client.post(
        "/memory/remember",
        headers={"X-Admin-Token": token},
        json={"text": "Failure B", "metadata": {"type": "failure", "tags": ["sandbox"]}},
    )
    client.post(
        "/memory/remember",
        headers={"X-Admin-Token": token},
        json={"text": "Success C", "metadata": {"type": "success", "tags": ["success"]}},
    )

    r = client.get("/memory/recall", params={"q": "", "mem_type": "rule", "tag": "paths", "top_k": 10})
    assert r.status_code == 200
    j = r.json()
    assert j["count"] >= 1
    assert all(it["metadata"]["type"] == "rule" for it in j["items"])
    assert all("paths" in (it["metadata"].get("tags") or []) for it in j["items"])