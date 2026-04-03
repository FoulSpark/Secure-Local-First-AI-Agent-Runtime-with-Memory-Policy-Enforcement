# src/spark/services/codegen_deterministic.py
from __future__ import annotations
import re
from typing import Optional

from .codegen_base import CodegenProvider


class DeterministicCodegen(CodegenProvider):
    """
    CI-safe deterministic backend.
    Goal: always produce runnable Python that prints something visible,
    without calling any external service.
    """

    def _extract_user_prompt(self, text: str) -> str:
        text = (text or "").strip()
        m = re.search(r"USER PROMPT:\s*(.*)\Z", text, flags=re.DOTALL | re.IGNORECASE)
        return (m.group(1).strip() if m else text)

    def _wrap_main(self, body: str) -> str:
        body = (body or "").rstrip()
        if not body:
            body = "print('hello')"
        # Ensure body is indented under main()
        indented = "\n".join(("    " + line) if line.strip() else "" for line in body.splitlines())
        return (
            "def main():\n"
            f"{indented}\n\n"
            "if __name__ == '__main__':\n"
            "    main()\n"
        )

    def generate_code(
        self,
        prompt: str,
        *,
        error: Optional[str] = None,
        previous_code: Optional[str] = None,
    ) -> str:
        raw = self._extract_user_prompt(prompt)
        p = (raw or "").strip()

        # If user literally provided python that includes print(), honor it.
        if "print(" in p:
            return self._wrap_main(p)

        # Common hello test
        if re.search(r"\bhello\b", p, flags=re.IGNORECASE):
            return self._wrap_main("print('hello')")

        # If EMPTY_OUTPUT happened, force a visible print
        if (error or "").startswith("EMPTY_OUTPUT"):
            return self._wrap_main("print('hello')")

        # Absolute fallback: always print something visible
        safe = (p[:80] or "hello").replace("\\", "\\\\").replace("'", "\\'")
        return self._wrap_main(f"print('{safe}')")
