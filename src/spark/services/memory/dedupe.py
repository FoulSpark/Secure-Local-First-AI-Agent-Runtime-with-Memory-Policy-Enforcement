from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Optional

from .base import MemoryRecord, MemoryService
from ...api_server import log_jsonl


def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


def _parse_iso(ts: str) -> Optional[datetime]:
    """
    Best-effort ISO parsing. Returns None on failure.
    """
    try:
        s = (ts or "").strip()
        if not s:
            return None
        # tolerate trailing Z
        return datetime.fromisoformat(s.replace("Z", "+00:00"))
    except Exception:
        return None


def _hash_text(s: str) -> str:
    """
    Stable short hash for deduping exact rule text.
    """
    return hashlib.sha256((s or "").strip().encode("utf-8")).hexdigest()[:16]


def _dedupe_key(*, mem_type: str, project: str, text: str, error_kind: str = "") -> str:
    t = (mem_type or "").strip().lower()
    p = (project or "").strip().lower()
    norm = " ".join((text or "").strip().split())
    if t == "failure":
        ek = (error_kind or "").strip().lower()
        raw = f"{t}|{p}|{norm}|{ek}"
    else:
        raw = f"{t}|{p}|{norm}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]


def _warnings_sig(warnings: Any) -> str:
    """
    Normalize warnings list into a stable signature.
    """
    if not isinstance(warnings, list):
        return ""
    return ",".join(sorted(map(str, warnings)))


@dataclass(frozen=True)
class DedupeConfig:
    """
    success_window_minutes:
      If a success with same (project,prompt) exists within this window,
      skip storing the new one.
    """
    success_window_minutes: int = 5

    # How many recent items to fetch when checking duplicates.
    # Keep it small: mem0 search costs and latency increase with top_k.
    scan_top_k_rules: int = 80
    scan_top_k_success: int = 80
    scan_top_k_failure: int = 120


class DedupeMemoryService:
    """
    Backend-agnostic dedupe wrapper for any MemoryService (in-memory, mem0, etc.)

    Dedupe strategy (simple + effective):
      - rule:
          dedupe by (project, type=rule, text_hash)
      - success:
          dedupe by (project, type=success, prompt) if a match exists within N minutes
          (requires prompt to be present in metadata)
      - failure:
          dedupe by (project, type=failure, failure_sig)
          failure_sig := error_kind + sorted(warnings)

    Important invariants:
      - Never throws: if dedupe fails, fall back to storing.
      - Does not change recall semantics: just forwards to backend.
    """

    def __init__(self, backend: MemoryService, *, cfg: Optional[DedupeConfig] = None) -> None:
        self.backend = backend
        self.cfg = cfg or DedupeConfig()

    def remember(self, *, run_id: str, text: str, metadata: dict[str, Any]) -> str:
        md = dict(metadata or {})
        mem_type = (md.get("type") or "").strip().lower()

        # Keep project consistent: wrapper expects project to be present for dedupe keys.
        # If callers forget, default to "spark" (same default used across your runtime).
        project = (md.get("project") or "").strip() or "spark"
        md["project"] = project

        # Deterministic dedupe across runs/time: tag a stable hash and pre-check.
        # This avoids unbounded growth for repeated identical signals.
        try:
            dk = (md.get("dedupe_key") or "").strip()
            if not dk:
                err_kind_for_key = ""
                if mem_type == "failure":
                    err_kind_for_key = md.get("error_kind") or ""
                dk = _dedupe_key(mem_type=mem_type, project=project, text=text, error_kind=str(err_kind_for_key))
                md["dedupe_key"] = dk
            dtag = f"dedupe:{dk}"
            tags = md.get("tags")
            if not isinstance(tags, list):
                tags = []
            if dtag not in tags:
                tags.append(dtag)
            md["tags"] = tags

            existing = self.backend.recall(
                "",
                top_k=1,
                filters={"project": project, "tag": dtag},
            )
            if existing:
                try:
                    log_jsonl(
                        "logs/audit.jsonl",
                        {
                            "type": "memory.dedupe_hit",
                            "mode": "tag",
                            "mem_type": mem_type,
                            "project": project,
                            "dedupe_key": dk,
                            "existing_id": existing[0].id,
                        },
                    )
                except Exception:
                    pass
                return existing[0].id
        except Exception:
            pass

        try:
            if mem_type == "rule":
                # Use stable text hash for exact rule dedupe.
                h = md.get("text_hash")
                if not isinstance(h, str) or not h.strip():
                    h = _hash_text(text)
                    md["text_hash"] = h

                # Fetch recent rules and check hash match.
                items = self.backend.recall(
                    "",
                    top_k=self.cfg.scan_top_k_rules,
                    filters={"project": project, "type": "rule"},
                )
                for r in reversed(items):
                    rmd = r.metadata or {}
                    if (rmd.get("text_hash") or "") == h:
                        try:
                            log_jsonl(
                                "logs/audit.jsonl",
                                {
                                    "type": "memory.dedupe_hit",
                                    "mode": "rule_text_hash",
                                    "mem_type": mem_type,
                                    "project": project,
                                    "existing_id": r.id,
                                },
                            )
                        except Exception:
                            pass
                        return r.id

            elif mem_type == "success":
                # Deduping success requires prompt in metadata.
                prompt = md.get("prompt")
                prompt = prompt.strip() if isinstance(prompt, str) else ""
                if prompt and self.cfg.success_window_minutes > 0:
                    items = self.backend.recall(
                        "",
                        top_k=self.cfg.scan_top_k_success,
                        filters={"project": project, "type": "success"},
                    )
                    now = _now_utc()
                    for r in reversed(items):
                        rmd = r.metadata or {}
                        if (rmd.get("prompt") or "").strip() != prompt:
                            continue

                        rdt = _parse_iso(r.created_ts)
                        if rdt is None:
                            # If timestamp missing/invalid, treat as non-dedupeable.
                            continue

                        if (now - rdt).total_seconds() < self.cfg.success_window_minutes * 60:
                            try:
                                log_jsonl(
                                    "logs/audit.jsonl",
                                    {
                                        "type": "memory.dedupe_hit",
                                        "mode": "success_window",
                                        "mem_type": mem_type,
                                        "project": project,
                                        "prompt": prompt,
                                        "existing_id": r.id,
                                    },
                                )
                            except Exception:
                                pass
                            return r.id

            elif mem_type == "failure":
                err_kind = md.get("error_kind")
                err_kind = err_kind.strip() if isinstance(err_kind, str) else ""
                sig = md.get("failure_sig")
                if not isinstance(sig, str) or not sig.strip():
                    sig = f"{err_kind}|{_warnings_sig(md.get('warnings'))}"
                    md["failure_sig"] = sig

                items = self.backend.recall(
                    "",
                    top_k=self.cfg.scan_top_k_failure,
                    filters={"project": project, "type": "failure"},
                )
                for r in reversed(items):
                    rmd = r.metadata or {}
                    if (rmd.get("failure_sig") or "") == sig:
                        try:
                            log_jsonl(
                                "logs/audit.jsonl",
                                {
                                    "type": "memory.dedupe_hit",
                                    "mode": "failure_sig",
                                    "mem_type": mem_type,
                                    "project": project,
                                    "error_kind": err_kind,
                                    "existing_id": r.id,
                                },
                            )
                        except Exception:
                            pass
                        return r.id

        except Exception:
            # Dedupe should never prevent storage.
            pass

        # Store through backend
        return self.backend.remember(run_id=run_id, text=text, metadata=md)

    def recall(
        self,
        query: str,
        *,
        top_k: int = 5,
        filters: Optional[dict[str, Any]] = None,
    ) -> list[MemoryRecord]:
        return self.backend.recall(query, top_k=top_k, filters=filters)

    def forget(
        self,
        *,
        ids: Optional[list[str]] = None,
        filters: Optional[dict[str, Any]] = None,
    ) -> int:
        """Forward to backend if it supports forget; otherwise return 0."""
        if hasattr(self.backend, "forget"):
            return self.backend.forget(ids=ids, filters=filters)
        return 0
