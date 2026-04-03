from __future__ import annotations

import json
import os
import time
import re
from pathlib import Path
from datetime import datetime, timezone

from ..config import load_settings
from ..storage.db import connect
from ..storage.observer_events import ContextEvent, insert_context_event
from ..storage.observer_events import fetch_last_events, ensure_context_events_table
from ..storage.nudge_suggestions import ensure_nudge_suggestions_table
from ..services.summarizer_gemini import GeminiSummarizer
from .nudge_engine import emit_suggestion, build_idle_suggestion
from .windows_active import get_active_window_process_and_title


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _truthy_env(name: str, default: str = "0") -> bool:
    return (os.getenv(name, default) or default).strip().lower() in {"1", "true", "yes", "on"}


def _redact_secrets(text: str) -> str:
    t = text or ""
    if not t:
        return t
    t = re.sub(r"(?i)api[_-]?key\s*[:=]\s*\S+", "api_key=<redacted>", t)
    t = re.sub(r"(?i)token\s*[:=]\s*\S+", "token=<redacted>", t)
    t = re.sub(r"(?i)secret\s*[:=]\s*\S+", "secret=<redacted>", t)
    return t


def _capture_ocr_excerpt(*, process_name: str) -> tuple[str, str]:
    """Returns (image_path, ocr_text_excerpt). Best-effort; returns ('','') on failure/disabled."""
    if not _truthy_env("OCR_ENABLED", "0"):
        return "", ""
    if not _truthy_env("OCR_SCREENSHOT_ENABLED", "0"):
        return "", ""
    engine = (os.getenv("OCR_ENGINE", "none") or "none").strip().lower()
    if engine != "pytesseract":
        return "", ""

    try:
        from PIL import ImageGrab
        import pytesseract
    except Exception:
        return "", ""

    out_dir = (os.getenv("OCR_ARTIFACT_DIR", "workspace/observer_artifacts") or "workspace/observer_artifacts").strip()
    max_w = int(os.getenv("OCR_IMAGE_MAX_WIDTH", "1280") or 1280)
    max_w = max(320, min(max_w, 3840))
    jpeg_q = int(os.getenv("OCR_JPEG_QUALITY", "60") or 60)
    jpeg_q = max(20, min(jpeg_q, 95))
    max_chars = int(os.getenv("OCR_MAX_CHARS", "2000") or 2000)
    max_chars = max(200, min(max_chars, 20000))
    redact = _truthy_env("OCR_REDACT_SECRETS", "1")

    # capture
    img = ImageGrab.grab(all_screens=True)
    try:
        w, h = img.size
        if w > max_w:
            nh = max(1, int(h * (max_w / float(w))))
            img = img.resize((int(max_w), int(nh)))
    except Exception:
        pass

    Path(out_dir).mkdir(parents=True, exist_ok=True)
    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")
    safe_proc = (process_name or "unknown").replace("\\", "_").replace("/", "_")
    fname = f"ocr_{ts}_{safe_proc}.jpg"
    fpath = str(Path(out_dir) / fname)
    try:
        img.save(fpath, format="JPEG", quality=int(jpeg_q))
    except Exception:
        # fallback: try png
        fpath = str(Path(out_dir) / fname.replace(".jpg", ".png"))
        try:
            img.save(fpath, format="PNG")
        except Exception:
            fpath = ""

    # OCR
    try:
        text = pytesseract.image_to_string(img)
    except Exception:
        text = ""
    text = (text or "").strip()
    if redact:
        text = _redact_secrets(text)
    if max_chars and len(text) > max_chars:
        text = text[:max_chars]
    return fpath, text


def main() -> int:
    settings = load_settings()

    enabled = (os.getenv("OBSERVER_ENABLED", "1") or "1").strip().lower() in {"1", "true", "yes", "on"}
    if not enabled:
        print("observer.disabled")
        return 0

    poll_ms = int(os.getenv("OBSERVER_POLL_MS", "750") or 750)
    poll_ms = max(200, min(poll_ms, 5000))

    hb_s = int(os.getenv("OBSERVER_HEARTBEAT_SEC", "10") or 10)
    hb_s = max(2, min(hb_s, 120))

    idle_sec = int(os.getenv("OBSERVER_IDLE_SEC", "180") or 180)
    idle_sec = max(10, min(idle_sec, 3600))

    stuck_repeat = int(os.getenv("OBSERVER_STUCK_REPEAT", "2") or 2)
    stuck_repeat = max(2, min(stuck_repeat, 10))

    nudge_enabled = (os.getenv("NUDGE_ENABLED", "1") or "1").strip().lower() in {"1", "true", "yes", "on"}

    ai_enabled = (os.getenv("NUDGE_USE_AI", "1") or "1").strip().lower() in {"1", "true", "yes", "on"}
    ai_on_ocr = _truthy_env("NUDGE_AI_ON_OCR", "1")
    ai_only_when_ocr = _truthy_env("NUDGE_AI_ONLY_WHEN_OCR", "1")
    ai = None
    if (ai_enabled or ai_on_ocr) and (settings.gemini_api_key or "").strip():
        try:
            ai = GeminiSummarizer(api_key=settings.gemini_api_key, model=settings.gemini_model)
        except Exception:
            ai = None

    last_hb = 0.0
    last_sig = ""
    last_change_ts = time.time()
    idle_emitted_at = 0.0
    idle_repeat_count = 0
    last_ocr_at_m = 0.0

    print("observer.start poll_ms=%s heartbeat_sec=%s db=%s" % (poll_ms, hb_s, settings.db_path))

    while True:
        now = time.time()

        # heartbeat
        if (now - last_hb) >= hb_s:
            with connect(settings.db_path) as conn:
                insert_context_event(
                    conn,
                    ContextEvent(
                        ts=_utc_now_iso(),
                        source="observer/windows",
                        kind="heartbeat",
                        payload={"ok": True},
                        severity="info",
                        privacy_level="safe",
                    ),
                )
                conn.commit()
            last_hb = now

        info = get_active_window_process_and_title()
        sig = (info.process_name or "") + "/" + (info.title_hash or "")
        if sig and sig != last_sig:
            last_change_ts = now
            idle_repeat_count = 0
            payload = {
                "process_name": info.process_name,
                "title_hash": info.title_hash,
            }
            if info.title_redacted:
                payload["title_redacted"] = info.title_redacted

            with connect(settings.db_path) as conn:
                insert_context_event(
                    conn,
                    ContextEvent(
                        ts=_utc_now_iso(),
                        source="observer/windows",
                        kind="active_app_changed",
                        payload=payload,
                        severity="info",
                        privacy_level="safe" if not info.title_redacted else "sensitive",
                    ),
                )
                conn.commit()

            # keep stdout low, but show something useful
            print("event.active_app_changed " + json.dumps({"process": info.process_name}, ensure_ascii=False))
            last_sig = sig

        # idle / stuck detection
        try:
            if last_sig and (now - last_change_ts) >= float(idle_sec) and (now - idle_emitted_at) >= float(idle_sec):
                idle_repeat_count += 1
                idle_emitted_at = now
                payload = {"process_name": (info.process_name or ""), "idle_sec": int(idle_sec)}

                kind = "idle" if idle_repeat_count < int(stuck_repeat) else "stuck_loop"

                # OCR enrichment (best-effort, rate limited)
                try:
                    ocr_cd = int(os.getenv("OCR_CAPTURE_COOLDOWN_SEC", "180") or 180)
                    ocr_cd = max(10, min(ocr_cd, 3600))
                except Exception:
                    ocr_cd = 180

                ocr_on_idle = _truthy_env("OCR_ON_IDLE", "0")
                ocr_on_stuck = _truthy_env("OCR_ON_STUCK", "1")

                should_ocr = (kind == "idle" and ocr_on_idle) or (kind == "stuck_loop" and ocr_on_stuck)
                now_m = time.monotonic()
                payload["ocr_engine"] = (os.getenv("OCR_ENGINE", "none") or "none").strip().lower()
                payload["ocr_attempted"] = False
                payload["ocr_error"] = ""
                payload["ocr_len"] = 0

                if should_ocr and (now_m - float(last_ocr_at_m)) >= float(ocr_cd):
                    payload["ocr_attempted"] = True
                    try:
                        img_path, ocr_text = _capture_ocr_excerpt(process_name=(info.process_name or ""))
                    except Exception as e:
                        img_path, ocr_text = "", ""
                        payload["ocr_error"] = str(e)[:200]

                    if img_path:
                        payload["ocr_image_path"] = img_path
                    if ocr_text:
                        payload["ocr_text"] = ocr_text
                    payload["ocr_len"] = int(len((ocr_text or "").strip()))

                    if img_path or ocr_text:
                        last_ocr_at_m = now_m

                with connect(settings.db_path) as conn:
                    insert_context_event(
                        conn,
                        ContextEvent(
                            ts=_utc_now_iso(),
                            source="observer/windows",
                            kind=kind,
                            payload=payload,
                            severity="info",
                            privacy_level="safe",
                        ),
                    )

                    if nudge_enabled:
                        ensure_context_events_table(conn)
                        ensure_nudge_suggestions_table(conn)
                        evs = fetch_last_events(conn, limit=25)
                        ocr_present = bool((payload.get("ocr_text") or "").strip() or (payload.get("ocr_image_path") or "").strip())
                        allow_ai_now = bool(ai is not None) and bool((ai_enabled or (ai_on_ocr and ocr_present)))
                        if ai_only_when_ocr and (not ocr_present):
                            allow_ai_now = False

                        if allow_ai_now:
                            try:
                                text = ai.nudge_from_events(evs)
                            except Exception:
                                text = build_idle_suggestion(info.process_name or "unknown", int(idle_sec))
                        else:
                            text = build_idle_suggestion(info.process_name or "unknown", int(idle_sec))

                        emit_suggestion(
                            conn,
                            now_iso=_utc_now_iso(),
                            trigger_kind=kind,
                            cooldown_key=f"{kind}:{info.process_name or 'unknown'}",
                            text=text,
                            meta={"process": info.process_name or ""},
                        )
                    conn.commit()

                print("event." + ("idle" if idle_repeat_count < int(stuck_repeat) else "stuck_loop"))
        except Exception:
            pass

        time.sleep(poll_ms / 1000.0)


if __name__ == "__main__":
    raise SystemExit(main())
