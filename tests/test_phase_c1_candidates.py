from __future__ import annotations

from fastapi.testclient import TestClient
from spark import api_server as api
from spark import worker


def test_c1_multi_candidate_selects_winner(client: TestClient, monkeypatch):
    # Stub codegen to return different code per candidate call.
    # Since candidates>1 => per candidate tries = 1, this is stable.

    calls = {"n": 0}

    def fake_generate_code(prompt: str, error=None, previous_code=None):
        calls["n"] += 1
        if calls["n"] == 1:
            return "x = 1"  # no print => EMPTY_OUTPUT => FAIL
        return "print(123)"  # success

    monkeypatch.setattr(api.STATE.codegen, "generate_code", fake_generate_code)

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

    # History should include both candidate attempts
    h = client.get(f"/agent/history/{run_id}")
    assert h.status_code == 200
    attempts = h.json()["attempts"]
    assert len(attempts) >= 2

    # Ensure rank_position is set for all attempts
    for attempt in attempts:
        assert "rank_position" in attempt
        assert isinstance(attempt["rank_position"], int)
        assert attempt["rank_position"] >= 1

    # Winner should have rank_position 1
    winner = [a for a in attempts if a.get("candidate") == sj.get("winner_candidate")]
    assert len(winner) == 1
    assert winner[0]["rank_position"] == 1

    # Check agent_runs has winner metadata
    run_snap = client.get(f"/agent/run/{run_id}")
    assert run_snap.status_code == 200
    run_data = run_snap.json()["run"]
    assert "winner_candidate" in run_data
    assert "winner_score" in run_data
    assert "candidates_total" in run_data
    assert run_data["candidates_total"] == 2
    assert run_data["winner_candidate"] == 2  # the second candidate that succeeded
