from __future__ import annotations
from dataclasses import dataclass
from typing import Any, Optional, Protocol


@dataclass(frozen=True)
class MemoryRecord:
    id: str
    text: str
    metadata: dict[str, Any]
    created_ts: str  # ISO string

class MemoryService(Protocol):
    def recall(
        self,
        query: str,
        *,
        top_k: int = 5,
        filters: Optional[dict[str, Any]] = None,
    ) -> list[MemoryRecord]:
        ...

    def remember(
        self,
        *,
        run_id: str,
        text: str,
        metadata: dict[str, Any],
    ) -> str:
        ...
