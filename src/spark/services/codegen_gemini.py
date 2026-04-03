from __future__ import annotations
from google import genai

WORKSPACE_RULES = """
PATH RULES (MANDATORY):
- You are running inside a sandbox with working directory = workspace/.
- Use ONLY relative paths under workspace. Example: "projects/spark_v2_phase1/README.md"
- NEVER use absolute paths like C:\\..., E:\\..., /etc, /home
- NEVER use parent traversal like ".." or "~"
- Prefer pathlib.Path for paths, but still relative.
- If you need to show the workspace root, assume it is ".".
"""


class GeminiCodegen:
    def __init__(self, api_key: str, model: str):
        self.client = genai.Client(api_key=api_key)
        self.model = model


    def generate_code(self, user_prompt: str, error: str | None = None, previous_code: str | None = None) -> str:
        system = """
You are a coding agent. Output ONLY valid Python code. No markdown fences. No explanations.
{WORKSPACE_RULES}
Rules:
- Must run without input()
- Write artifacts ONLY under workspace root. Use relative paths. Prefer pathlib.Path.
- After writing files, print exactly one line per artifact: ARTIFACT: <relative_path> (e.g. ARTIFACT: calculator.html, never workspace/... or workspace\\\\...)
- Must print a visible result (e.g. print("ARTIFACT: file.html") after writing)
- Must include imports
- Keep it small and direct
- If fixing an error, change only what is necessary
- CRITICAL: Output must be valid Python only. Do NOT put HTML, CSS, or JavaScript syntax directly in the Python source. For web content: write HTML/CSS/JS to separate files using open(path, "w").write(...) with the content in strings, then print("ARTIFACT: <path>").
"""
        system = system.format(WORKSPACE_RULES=WORKSPACE_RULES)
        fix = ""
        if error:
            fix = f"\nThe previous run failed with this error:\n{error}\n"
        if previous_code:
            fix += f"\nPrevious code was:\n{previous_code}\n"

        prompt = f"{system}\nUser request:\n{user_prompt}\n{fix}"

        resp = self.client.models.generate_content(model=self.model, contents=prompt)
        return (resp.text or "").strip()
