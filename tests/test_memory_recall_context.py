from __future__ import annotations

from spark import api_server as api


def test_memory_context_orders_rule_failure_success(client):
    # Seed 3 types via operator endpoint
    token = "change-me-super-secret"

    client.post(
        "/memory/remember",
        headers={"X-Admin-Token": token},
        json={"text": "Always use relative paths", "metadata": {"type": "rule", "tags": ["paths"]}},
    )
    client.post(
        "/memory/remember",
        headers={"X-Admin-Token": token},
        json={"text": "Policy blocked when using absolute paths", "metadata": {"type": "failure", "tags": ["policy"]}},
    )
    client.post(
        "/memory/remember",
        headers={"X-Admin-Token": token},
        json={"text": "Printed output successfully with print()", "metadata": {"type": "success", "tags": ["success"]}},
    )

    s = api._memory_recall_context("paths print", top_k=5, max_chars=2000)
    assert "PROJECT MEMORY" in s
    assert "[RULES]" in s
    assert "[FAILURES]" in s
    assert "[SUCCESSES]" in s

    # Must appear in this order
    assert s.index("[RULES]") < s.index("[FAILURES]") < s.index("[SUCCESSES]")


def test_memory_context_fallback_to_global_rules(client):
    token = "change-me-super-secret"

    client.post(
        "/memory/remember",
        headers={"X-Admin-Token": token},
        json={"text": "Rule X global", "metadata": {"type": "rule", "tags": ["global"]}},
    )

    # Query that likely has no hits -> should still inject rules
    s = api._memory_recall_context("no-such-query-token-xyz", top_k=5, max_chars=2000)
    assert "[RULES]" in s
    assert "Rule X global" in s


def test_memory_context_budget_is_enforced(client):
    token = "change-me-super-secret"

    # Add several long rules
    for i in range(10):
        client.post(
            "/memory/remember",
            headers={"X-Admin-Token": token},
            json={"text": f"R{i} " + ("A" * 300), "metadata": {"type": "rule", "tags": ["budget"]}},
        )

    s = api._memory_recall_context("budget", top_k=10, max_chars=500)
    assert len(s) <= 520  # small slack for newlines/ellipsis
    assert "PROJECT MEMORY" in s
    assert "[RULES]" in s

def test_success_is_capped(client):
    token = "change-me-super-secret"

    for i in range(5):
        client.post(
            "/memory/remember",
            headers={"X-Admin-Token": token},
            json={
                "text": f"Success {i}",
                "metadata": {"type": "success", "tags": ["success"]},
            },
        )

    s = api._memory_recall_context("Success", top_k=10, max_chars=2000)

    # Only 2 successes should appear
    assert s.count("- Success") <= 2
def test_rules_appear_before_failures(client):
    token = "change-me-super-secret"

    client.post(
        "/memory/remember",
        headers={"X-Admin-Token": token},
        json={"text": "Rule first", "metadata": {"type": "rule"}},
    )
    client.post(
        "/memory/remember",
        headers={"X-Admin-Token": token},
        json={"text": "Failure later", "metadata": {"type": "failure"}},
    )

    s = api._memory_recall_context("Rule Failure", top_k=5)

    assert s.index("[RULES]") < s.index("[FAILURES]")
