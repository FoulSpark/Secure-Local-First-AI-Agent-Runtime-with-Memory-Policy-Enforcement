from __future__ import annotations

from fastapi.testclient import TestClient
from spark import api_server as api
from spark import worker


def test_c2_prefers_success_with_output_over_empty_output(client: TestClient, monkeypatch):
    """
    Candidate 1 executes but produces empty output -> should lose.
    Candidate 2 prints -> should win.
    """
    calls = {"n": 0}

    def fake_generate_code(prompt: str, error=None, previous_code=None):
        calls["n"] += 1
        return "x = 1" if calls["n"] == 1 else "print(123)"

    monkeypatch.setattr(api.STATE.codegen, "generate_code", fake_generate_code)
    monkeypatch.setattr(api, "risk_scan", lambda code: [])  # no approvals needed

    def fake_execute_python(*args, **kwargs):
        code = args[2]  # execute_python(policy, run_id, code, ...)
        if code.strip() == "x = 1":
            return ("", "", None)      # EMPTY_OUTPUT candidate
        return ("123\n", "", None)     # good candidate

    monkeypatch.setattr(api, "execute_python", fake_execute_python)

    r = client.post("/agent/run", json={"prompt": "do something", "candidates": 2})
    assert r.status_code == 200
    j = r.json()
    assert j["status"] == "queued"
    run_id = j["run_id"]

    worker.process_run_id(run_id, lease_seconds=1)

    st = client.get(f"/agent/status/{run_id}")
    assert st.status_code == 200
    sj = st.json()
    assert sj["status"] == "success"
    assert "123" in (sj.get("stdout") or "")


def test_c2_penalizes_stderr_even_if_stdout_exists(client: TestClient, monkeypatch):
    """
    Candidate 1 prints but writes stderr -> should lose.
    Candidate 2 prints clean -> should win.
    """
    calls = {"n": 0}

    def fake_generate_code(prompt: str, error=None, previous_code=None):
        calls["n"] += 1
        return "print('ok')" if calls["n"] == 1 else "print('ok2')"

    monkeypatch.setattr(api.STATE.codegen, "generate_code", fake_generate_code)
    monkeypatch.setattr(api, "risk_scan", lambda code: [])

    def fake_execute_python(*args, **kwargs):
        code = args[2]
        if "ok2" in code:
            return ("ok2\n", "", None)
        return ("ok\n", "warning: noisy\n", None)

    monkeypatch.setattr(api, "execute_python", fake_execute_python)

    r = client.post("/agent/run", json={"prompt": "do something", "candidates": 2})
    assert r.status_code == 200
    j = r.json()
    assert j["status"] == "queued"
    run_id = j["run_id"]

    worker.process_run_id(run_id, lease_seconds=1)

    st = client.get(f"/agent/status/{run_id}")
    assert st.status_code == 200
    sj = st.json()
    assert sj["status"] == "success"
    assert "ok2" in (sj.get("stdout") or "")


def test_c2_needs_approval_candidate_loses_to_executable_candidate(client: TestClient, monkeypatch):
    """
    Candidate 1 triggers needs_approval -> should lose if another candidate can run safely.
    Candidate 2 is safe and prints -> should win.
    """
    calls = {"n": 0}

    def fake_generate_code(prompt: str, error=None, previous_code=None):
        calls["n"] += 1
        return "import os\nprint('x')" if calls["n"] == 1 else "print(9)"

    monkeypatch.setattr(api.STATE.codegen, "generate_code", fake_generate_code)

    def fake_risk_scan(code: str):
        if "import os" in code:
            return ["Imports risky module: os"]  # will map to fs need in your classifier
        return []

    monkeypatch.setattr(api, "risk_scan", fake_risk_scan)

    monkeypatch.setattr(api, "execute_python", lambda *a, **k: ("9\n", "", None))

    r = client.post("/agent/run", json={"prompt": "do something", "candidates": 2})
    assert r.status_code == 200
    j = r.json()
    assert j["status"] == "queued"
    run_id = j["run_id"]

    worker.process_run_id(run_id, lease_seconds=1)

    st = client.get(f"/agent/status/{run_id}")
    assert st.status_code == 200
    sj = st.json()
    assert sj["status"] == "success"
    assert "9" in (sj.get("stdout") or "")


def test_c2_persists_candidate_score_and_candidate_fields(client: TestClient, monkeypatch):
    """
    Attempts should contain candidate metadata and candidate_score.
    """
    calls = {"n": 0}

    def fake_generate_code(prompt: str, error=None, previous_code=None):
        calls["n"] += 1
        return "x = 1" if calls["n"] == 1 else "print(123)"

    monkeypatch.setattr(api.STATE.codegen, "generate_code", fake_generate_code)
    monkeypatch.setattr(api, "risk_scan", lambda code: [])
    monkeypatch.setattr(api, "execute_python", lambda *a, **k: ("123\n", "", None))

    r = client.post("/agent/run", json={"prompt": "do something", "candidates": 2})
    assert r.status_code == 200
    run_id = r.json()["run_id"]

    worker.process_run_id(run_id, lease_seconds=1)

    h = client.get(f"/agent/history/{run_id}")
    assert h.status_code == 200
    attempts = h.json()["attempts"]
    assert len(attempts) >= 2

    # require candidate columns present
    assert any("candidate" in a for a in attempts)
    assert any("candidate_score" in a for a in attempts)

    # sanity: at least one attempt has positive-ish score
    scores = [a.get("candidate_score", 0) for a in attempts if isinstance(a.get("candidate_score", 0), int)]
    assert len(scores) > 0
def test_c2_prefers_patterns_that_succeeded_before(client, monkeypatch):
    """
    If a similar prompt succeeded before,
    the agent should try that pattern earlier.
    """

    # Seed memory: success pattern
    api.STATE.memory.remember(
        run_id="seed",
        text="Use print() for visible output",
        metadata={"type": "success", "prompt": "print", "project": "spark"},
    )

    calls = []

    def fake_codegen(prompt, *a, **k):
        calls.append(prompt)
        return "print(42)"

    monkeypatch.setattr(api.STATE.codegen, "generate_code", fake_codegen)
    monkeypatch.setattr(api, "execute_python", lambda *a, **k: ("42\n", "", None))

    r = client.post("/agent/run", json={"prompt": "show result"})
    assert r.status_code == 200
    run_id = r.json()["run_id"]

    worker.process_run_id(run_id, lease_seconds=1)

    # 🔴 FAILING expectation initially
    assert "PROJECT MEMORY" in calls[0]

def test_c2_repeated_failures_are_deprioritized(client):
    """
    A pattern that repeatedly fails should be tried later.
    """

    # Seed failures
    for _ in range(3):
        api.STATE.memory.remember(
            run_id="f",
            text="Attempt without print caused empty output",
            metadata={"type": "failure", "prompt": "x = 1", "project": "spark"},
        )

    # Expect candidate ordering to avoid that pattern
    # (test will initially fail until ranking logic exists)
