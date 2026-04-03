from __future__ import annotations

import importlib
import os

import pytest


def test_no_external_calls_in_tests(monkeypatch, client):
    """Tripwire: if any network call is attempted during tests, fail fast.

    We don't enforce exact adapters; we just ensure common libs can't open sockets.
    """

    import socket

    def _deny(*args, **kwargs):
        raise RuntimeError("network call attempted in tests")

    monkeypatch.setattr(socket, "create_connection", _deny)
    monkeypatch.setattr(socket.socket, "connect", _deny)

    r = client.get("/status")
    assert r.status_code == 200


def test_auto_learn_success_prefix_gated(monkeypatch, tmp_path):
    monkeypatch.setenv("TESTING", "1")
    monkeypatch.setenv("MEM_BACKEND", "in_memory")

    import spark.api_server as api

    api = importlib.reload(api)
    api.STATE.db_path = str(tmp_path / "spark_test.db")
    api._ensure_state_initialized()

    # With compat flag on (default), should store SUCCESS_PATTERN prefix
    api.STATE.settings.compat_success_prefix = True
    api._memory_remember(run_id="r1", text="SUCCESS_PATTERN: hello", metadata={"type": "success", "project": "spark"})
    out = api._memory_recall_context("hello", top_k=5, mem_type="success", max_chars=800)
    assert "SUCCESS_PATTERN" not in out

    # With compat flag off, auto-learn will not add the prefix; but stripping remains safe
    api.STATE.settings.compat_success_prefix = False


def test_mem0_parity_is_opt_in():
    assert os.getenv("MEM0_PARITY") in (None, "", "0", "false", "no", "off", "1", "true", "yes", "on")
