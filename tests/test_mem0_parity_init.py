import os
from mem0 import MemoryClient
import pytest

from spark.services.memory.mem0_service import Mem0MemoryService

def test_mem0_parity_does_not_mock(monkeypatch):
    monkeypatch.setenv("TESTING", "1")
    monkeypatch.setenv("MEM0_PARITY", "1")

    # Mock MemoryClient to avoid real API calls and validation during init
    import mem0.client.main
    original_init = mem0.client.main.MemoryClient.__init__
    def fake_init(self, *args, **kwargs):
        # We don't call original_init to avoid Project validation
        self.add = lambda *a, **k: None
        self.search = lambda *a, **k: None

    monkeypatch.setattr(mem0.client.main.MemoryClient, "__init__", fake_init)

    svc = Mem0MemoryService(api_key="fake-key-ok-for-shape", project="spark")

    # This is the key assertion: no MagicMock
    from unittest.mock import MagicMock
    assert not isinstance(svc.client, MagicMock)
    assert callable(getattr(svc.client, "add", None))
    assert callable(getattr(svc.client, "search", None))


def test_mem0_disabled_in_tests_without_parity(monkeypatch):
    monkeypatch.setenv("TESTING", "1")
    monkeypatch.delenv("MEM0_PARITY", raising=False)
    monkeypatch.delenv("ALLOW_MEM0_IN_TESTS", raising=False)

    with pytest.raises(RuntimeError):
        Mem0MemoryService(api_key="x", project="spark")
