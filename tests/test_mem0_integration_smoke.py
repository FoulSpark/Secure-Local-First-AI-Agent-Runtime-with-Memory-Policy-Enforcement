import os
import time
import uuid
import pytest
import logging

from spark.services.memory.mem0_service import Mem0MemoryService


def _enabled() -> bool:
    v = (os.getenv("MEM0_PARITY") or os.getenv("ALLOW_MEM0_IN_TESTS") or "").strip().lower()
    return v in {"1", "true", "yes", "on"}


def _env(name: str) -> str:
    v = (os.getenv(name) or "").strip()
    assert v, f"Missing env var: {name}"
    return v


def _float_env(name: str, default: float) -> float:
    v = (os.getenv(name) or "").strip()
    if not v:
        return float(default)
    try:
        return float(v)
    except Exception:
        return float(default)


def _is_network_unreachable_error(e: BaseException) -> bool:
    msg = str(e).lower()
    return (
        ("getaddrinfo failed" in msg)
        or ("name resolution" in msg)
        or ("nodename nor servname" in msg)
        or ("connecterror" in msg)
        or ("network is unreachable" in msg)
        or ("failed to establish a new connection" in msg)
    )


class _ListHandler(logging.Handler):
    def __init__(self):
        super().__init__()
        self.records: list[logging.LogRecord] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.records.append(record)


def _saw_dns_log(records: list[logging.LogRecord]) -> bool:
    for r in records:
        try:
            msg = str(r.getMessage()).lower()
            if "getaddrinfo failed" in msg:
                return True
        except Exception:
            continue
    return False


@pytest.mark.skipif(not _enabled(), reason="MEM0_PARITY not enabled")
def test_mem0_write_then_recall_eventually_returns(monkeypatch):
    # Ensure we are NOT using a mocked client
    monkeypatch.setenv("TESTING", "1")
    monkeypatch.setenv("MEM0_PARITY", "1")

    api_key = _env("MEM0_API_KEY")
    project = (os.getenv("MEM_PROJECT") or "spark").strip()

    try:
        svc = Mem0MemoryService(api_key=api_key, project=project)
    except Exception as e:
        if _is_network_unreachable_error(e):
            pytest.skip(f"Mem0 unreachable in this environment: {e}")
        raise

    token = uuid.uuid4().hex
    marker = f"mem0_integration_smoke token={token} paths rule"
    run_id = f"manual:{uuid.uuid4().hex[:8]}"

    mid = svc.remember(
        run_id=run_id,
        text=marker,
        metadata={"type": "rule", "tags": ["smoke", "paths"], "source": "pytest"},
    )
    assert isinstance(mid, str) and mid.strip()

    # Poll: indexing can be async
    timeout_sec = _float_env("MEM0_SMOKE_TIMEOUT_SEC", 240.0)
    poll_sec = _float_env("MEM0_SMOKE_POLL_SEC", 5.0)

    deadline = time.time() + timeout_sec
    got = []

    mem0_logger = logging.getLogger("mem0.client.utils")
    h = _ListHandler()
    mem0_logger.addHandler(h)
    mem0_logger.setLevel(logging.ERROR)
    while time.time() < deadline:
        try:
            # Scope recall to the same run_id we used when writing. This avoids
            # implicit null-run scoping pitfalls in Mem0 and makes the smoke
            # test deterministic even when other memories exist for this user.
            got = svc.recall(
                f"token={token}",
                top_k=10,
                filters={"project": project, "run_id": run_id},
            )
        except Exception as e:
            if _is_network_unreachable_error(e):
                pytest.skip(f"Mem0 unreachable in this environment: {e}")
            raise

        if got:
            sample = [((m.text or "")[:120]) for m in got[:3]]
            print(f"[mem0-smoke] got={len(got)} sample={sample}")
        if any(token in (m.text or "") for m in got):
            break
        if _saw_dns_log(h.records):
            pytest.skip("Mem0 unreachable in this environment (DNS failure in mem0 logs)")
        time.sleep(poll_sec)

    mem0_logger.removeHandler(h)

    assert any(token in (m.text or "") for m in got), (
        f"Mem0 did not return the written memory within {timeout_sec:.0f}s. "
        "This means search/scoping is still wrong or indexing is not happening."
    )