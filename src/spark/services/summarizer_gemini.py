from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable

from google import genai

from ..storage.blocks import Block


def _blocks_to_text(blocks: Iterable[Block]) -> str:
    lines = []
    for b in blocks:
        mins = max(1, int(b.duration_sec) // 60)
        lines.append(f"{b.start_ts} → {b.end_ts} ({mins}m) | {b.app} | {b.window_title}")
    return "\n".join(lines)


@dataclass
class GeminiSummarizer:
    api_key: str
    model: str

    def __post_init__(self) -> None:
        self.client = genai.Client(api_key=self.api_key)

    def assist_now(self, blocks: list[Block]) -> str:
        timeline = _blocks_to_text(blocks)
        prompt = f"""
You are a productivity assistant. Based ONLY on this recent activity timeline, answer:
1) What is the user likely doing right now?
2) One helpful next-step suggestion.
Be concise (<= 8 lines). If uncertain, say so.

RECENT TIMELINE:
{timeline}
"""
        resp = self.client.models.generate_content(model=self.model, contents=prompt)
        return (resp.text or "").strip()

    def nudge_from_events(self, events: list[dict]) -> str:
        lines = []
        ocr_excerpt = ""
        for e in (events or [])[:40]:
            ts = str(e.get("ts") or "")
            kind = str(e.get("kind") or "")
            payload = e.get("payload") or {}
            proc = str(payload.get("process_name") or "")
            exit_code = payload.get("exit_code")
            cmd = str(payload.get("command") or "")

            if not ocr_excerpt:
                o = (payload.get("ocr_text") or "").strip()
                if o:
                    ocr_excerpt = o

            if kind in {"active_app_changed", "idle", "stuck_loop"}:
                s = f"{ts} | {kind} | {proc}".strip()
            elif kind in {"command_run", "error_seen"}:
                s = f"{ts} | {kind} | exit={exit_code} | {cmd}".strip()
            else:
                s = f"{ts} | {kind}".strip()
            lines.append(s)

        ctx = "\n".join(lines)
        if ocr_excerpt:
            ocr_excerpt = ocr_excerpt.strip()[:2000]
        prompt = f"""
You are an always-on local assistant. Based ONLY on the event stream below, produce ONE helpful nudge for the user.

Output rules:
- Output plain text only.
- Max 8 lines.
- First line: a short title.
- Then 2-5 bullet points with concrete next actions.
- If uncertain, say what extra info is needed.

If provided, the OCR text is text extracted from the user's current screen/window. Use it to be more specific.

OCR TEXT (optional):
{ocr_excerpt}

EVENTS (newest first):
{ctx}
"""
        resp = self.client.models.generate_content(model=self.model, contents=prompt)
        return (resp.text or "").strip()

    def daily_summary(self, blocks: list[Block]) -> str:
        timeline = _blocks_to_text(blocks)
        prompt = f"""
You are a productivity assistant. Create a daily summary from the timeline below.
Output markdown with:
- Top activities (bullets)
- Approx focus blocks (rough guesses okay)
- 3 actionable suggestions for tomorrow
Keep it under 250 words.

TIMELINE:
{timeline}
"""
        resp = self.client.models.generate_content(model=self.model, contents=prompt)
        return (resp.text or "").strip()
