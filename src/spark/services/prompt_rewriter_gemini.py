from __future__ import annotations

import os

from google import genai


class GeminiPromptRewriter:
    def __init__(self, api_key: str, model: str):
        self.client = genai.Client(api_key=api_key)
        self.model = model

    def rewrite(self, user_prompt: str) -> str:
        system = (
            "You are a prompt converter. Rewrite the user's request into a precise, unambiguous software specification. "
            "Output ONLY the rewritten prompt text (no markdown, no JSON, no preamble).\n"
            "Rules:\n"
            "- Preserve user intent; do not change requirements.\n"
            "- If missing, infer reasonable defaults that make it runnable and useful.\n"
            "- Add acceptance criteria as bullet points starting with 'AC:'.\n"
            "- Add constraints: Python 3.11, no network unless explicitly requested, no input() unless explicitly requested.\n"
            "- If the user asks for UI/UX or an app UI and does not explicitly request desktop UI (tkinter/pyqt/wx), prefer a WEB UI artifact.\n"
            "- If the user request can be satisfied with a single HTML file, require a single self-contained HTML file (inline CSS + inline JS).\n"
            "- If the request requires complex logic or a backend (Option 2), require a Python script that generates the necessary files (e.g., an HTML file and any required assets).\n"
            "GENERAL FILE OUTPUT RULES (MUST FOLLOW):\n"
            "  - Write artifacts ONLY under workspace. Use relative paths only. Prefer pathlib.Path.\n"
            "  - Do NOT use '..' or absolute paths (no C:\\, no /).\n"
            "  - The program MUST print exactly one line per artifact: ARTIFACT: <relative_path>\n"
            "    Example: ARTIFACT: chess_game.html (NOT workspace/... or workspace\\\\...)\n"
            "  - Only write inside workspace; no other file locations.\n"
            "- Keep it concise but complete.\n"
        )

        prompt = f"{system}\nUSER PROMPT:\n{(user_prompt or '').strip()}\n"
        resp = self.client.models.generate_content(model=self.model, contents=prompt)
        return (resp.text or "").strip()


def rewrite_prompt_if_enabled(*, prompt: str, api_key: str, model: str) -> tuple[str, str]:
    enabled = (os.getenv("PROMPT_CONVERTER", "0") or "0").strip().lower() in {"1", "true", "yes", "on"}
    if not enabled:
        return prompt, ""

    if os.getenv("TESTING", "0") == "1":
        return (prompt or ""), ""

    p = (prompt or "").strip()
    if not p:
        return prompt, ""

    if not (api_key or "").strip():
        return prompt, ""
    if not (model or "").strip():
        model = "gemini-2.5-flash"

    rewriter = GeminiPromptRewriter(api_key=api_key, model=model)
    rewritten = (rewriter.rewrite(p) or "").strip()
    if not rewritten:
        return prompt, ""
    return rewritten, p
