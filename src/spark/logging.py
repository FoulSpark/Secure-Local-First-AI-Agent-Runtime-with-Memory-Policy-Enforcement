from __future__ import annotations
import json
import os
import datetime
from typing import Any, Dict

_DEFAULT_MAX_BYTES = int(os.getenv("SPARK_LOG_MAX_BYTES", "5242880") or "5242880")

def ensure_dir(path: str) -> None:
    os.makedirs(path, exist_ok=True)

def _rotate_if_needed(log_path: str, *, max_bytes: int) -> None:
    try:
        if max_bytes <= 0:
            return
        if not os.path.exists(log_path):
            return
        if os.path.getsize(log_path) <= max_bytes:
            return

        ts = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
        rotated = f"{log_path}.{ts}"
        os.replace(log_path, rotated)
    except Exception:
        # Never break the app due to logging/rotation.
        pass

def log_jsonl(log_path: str, event: Dict[str, Any]) -> None:
    ensure_dir(os.path.dirname(log_path) or ".")
    _rotate_if_needed(log_path, max_bytes=_DEFAULT_MAX_BYTES)
    event = dict(event)
    event.setdefault("ts", datetime.datetime.now().isoformat(timespec="seconds"))
    with open(log_path, "a", encoding="utf-8") as f:
        f.write(json.dumps(event, ensure_ascii=False) + "\n")
