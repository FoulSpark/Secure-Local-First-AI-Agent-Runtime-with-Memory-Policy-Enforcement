import os
import sys
from pathlib import Path
import pytest
from fastapi.testclient import TestClient

def pytest_configure(config):
    os.environ.setdefault("TESTING", "1")

    # Allow `import tests.*` from test modules when running under pytest.
    root = str(Path(__file__).resolve().parents[1])
    if root not in sys.path:
        sys.path.insert(0, root)

@pytest.fixture()
def client(monkeypatch, tmp_path):
    monkeypatch.setenv("MEMORY_ADMIN_TOKEN", "change-me-super-secret")
    monkeypatch.setenv("MEM_BACKEND", "in_memory")
    monkeypatch.setenv("MEM_PROJECT", "spark")

    # Isolate DB per test and ensure the worker uses the same DB.
    dbp = str(tmp_path / "spark_test.db")
    monkeypatch.setenv("SPARK_DB_PATH", dbp)
    monkeypatch.setenv("DB_PATH", dbp)
    monkeypatch.setenv("SPARK_TEST_DB_PATH", dbp)

    # IMPORTANT: import after env is set
    from spark.api_server import app

    with TestClient(app) as c:
        yield c

@pytest.fixture()
def run_worker_once(monkeypatch):
    """Run the background worker exactly once (process at most one queued job)."""
    monkeypatch.setenv("TESTING", "1")
    from spark import worker

    def _run():
        return worker.process_one(lease_seconds=1)

    return _run


@pytest.fixture()
def drain_queue(monkeypatch):
    """Drain all queued jobs using the background worker."""
    monkeypatch.setenv("TESTING", "1")
    from spark import worker

    def _drain(max_jobs: int = 50):
        n = 0
        while n < max_jobs:
            rid = worker.process_one(lease_seconds=1)
            if rid is None:
                break
            n += 1
        return n

    return _drain