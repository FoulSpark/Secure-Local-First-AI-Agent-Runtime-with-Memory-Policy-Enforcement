# =========================
# src/spark/services/codegen_base.py
# Phase 3.1 - CodegenProvider interface
# =========================
from __future__ import annotations

from typing import Optional, Protocol


class CodegenProvider(Protocol):
    """
    Provider interface for code generation.

    IMPORTANT:
    - Must be deterministic in tests/CI.
    - Must not execute code or touch policy/sandbox.
    """

    def generate_code(
        self,
        prompt: str,
        *,
        error: Optional[str] = None,
        previous_code: Optional[str] = None,
    ) -> str:
        ...
