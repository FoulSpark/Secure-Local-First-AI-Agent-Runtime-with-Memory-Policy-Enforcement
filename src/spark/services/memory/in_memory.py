from __future__ import annotations

import json
import hashlib
import uuid
from datetime import datetime, timezone, timedelta
from typing import Any, Optional

from .base import MemoryRecord


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _parse_iso(ts: str) -> Optional[datetime]:
    try:
        return datetime.fromisoformat((ts or "").replace("Z", "+00:00"))
    except Exception:
        return None


def _hash_text(s: str) -> str:
    return hashlib.sha256((s or "").encode("utf-8")).hexdigest()[:16]


class InMemoryMemoryService:
    """
    Simple stub: stores records in-process.
    Recall uses cheap token-hit scoring (query over text + metadata JSON).
    Supports basic filters (project/type/tag/run_id) and dedupe.
    """

    def __init__(self, *, dedupe_success_minutes: int = 5) -> None:
        self._items: list[MemoryRecord] = []
        self._dedupe_success_minutes = max(0, int(dedupe_success_minutes))

    # ----------------------------
    # Filtering helpers
    # ----------------------------
    def _filter_items(self, filters: dict[str, Any] | None) -> list[MemoryRecord]:
        if not filters:
            return list(self._items)

        f_project = (filters.get("project") or "").strip()
        f_type = (filters.get("type") or "").strip().lower()
        f_tag = (filters.get("tag") or "").strip().lower()
        f_run_id = (filters.get("run_id") or "").strip()

        out: list[MemoryRecord] = []
        for r in self._items:
            md = r.metadata or {}

            if f_project and (md.get("project") or "") != f_project:
                continue

            if f_type and (str(md.get("type") or "").strip().lower() != f_type):
                continue

            if f_run_id and (str(md.get("run_id") or "").strip() != f_run_id):
                continue

            if f_tag:
                tags = md.get("tags") or []
                if not isinstance(tags, list):
                    tags = []
                tags_l = {str(t).strip().lower() for t in tags if str(t).strip()}
                if f_tag not in tags_l:
                    continue

            out.append(r)

        return out

    # ----------------------------
    # Public API
    # ----------------------------
    def remember(self, *, run_id: str, text: str, metadata: dict[str, Any]) -> str:
        md = {**(metadata or {}), "run_id": run_id}
        mtype = (md.get("type") or "").strip().lower()
        project = md.get("project")
        now = datetime.now(timezone.utc)

        # Add deterministic text hash (handy for debugging / dedupe visibility)
        md.setdefault("text_hash", _hash_text(text or ""))

        # ---- DEDUPE: rules by exact text (within same project/type) ----
        if mtype == "rule":
            for r in reversed(self._items):
                rmd = r.metadata or {}
                if (
                    rmd.get("project") == project
                    and (rmd.get("type") or "").strip().lower() == "rule"
                    and (r.text or "") == (text or "")
                ):
                    return r.id  # already have it

        # ---- DEDUPE: success by prompt within N minutes OR if text unchanged ----
        if mtype == "success":
            prompt = md.get("prompt")  # add this metadata when saving success
            # allow per-call override; otherwise fall back to ctor default
            window_min = md.get("dedupe_window_min")
            if window_min is None:
                window_min = self._dedupe_success_minutes
            window_min = max(0, int(window_min))

            for r in reversed(self._items):
                rmd = r.metadata or {}
                if rmd.get("project") != project or (rmd.get("type") or "").strip().lower() != "success":
                    continue

                # same prompt within time window
                if prompt and rmd.get("prompt") == prompt and window_min > 0:
                    created = _parse_iso(r.created_ts)
                    if created is not None:
                        age = now - created
                        if age <= timedelta(minutes=window_min):
                            return r.id

                # identical content (fallback)
                if (r.text or "") == (text or ""):
                    return r.id

        # ---- DEDUPE: failure by (error_kind + warnings signature) ----
        if mtype == "failure":
            ek = md.get("error_kind") or ""
            ws = md.get("warnings") or []
            if not isinstance(ws, list):
                ws = []
            sig = f"{ek}|{','.join(sorted(map(str, ws)))}"

            for r in reversed(self._items):
                rmd = r.metadata or {}
                if rmd.get("project") != project or (rmd.get("type") or "").strip().lower() != "failure":
                    continue

                rek = rmd.get("error_kind") or ""
                rws = rmd.get("warnings") or []
                if not isinstance(rws, list):
                    rws = []
                rsig = f"{rek}|{','.join(sorted(map(str, rws)))}"

                if sig and rsig == sig:
                    return r.id

        # store new record
        mid = uuid.uuid4().hex[:12]
        rec = MemoryRecord(
            id=mid,
            text=text,
            metadata=md,
            created_ts=_now_iso(),
        )
        self._items.append(rec)
        return mid

    def recall(self, query: str, top_k: int = 5, filters: dict | None = None) -> list[MemoryRecord]:
        q = (query or "").strip()
        top_k = max(1, int(top_k or 5))

        items = self._filter_items(filters)

        # Empty query => most recent (within filters)
        if not q:
            return sorted(items, key=lambda r: r.created_ts, reverse=True)[:top_k]

        ql = q.lower()
        q_tokens = [t for t in ql.split() if t]

        def haystack(rec: MemoryRecord) -> str:
            # Search text + metadata in a deterministic way
            t = (rec.text or "").lower()
            md = rec.metadata or {}
            m = json.dumps(md, ensure_ascii=False, sort_keys=True).lower()
            return t + "\n" + m

        scored: list[tuple[int, str, MemoryRecord]] = []
        for r in items:
            h = haystack(r)

            s = 0
            # token hit score
            for tok in q_tokens:
                if tok and tok in h:
                    s += 1

            # small bonus for exact substring match
            if ql in h:
                s += 2

            if s > 0:
                scored.append((s, r.created_ts, r))

        # No fallback here. If nothing matches, return [].
        scored.sort(key=lambda x: (x[0], x[1]), reverse=True)
        return [r for _, __, r in scored[:top_k]]

    def forget(
        self,
        *,
        ids: Optional[list[str]] = None,
        filters: Optional[dict[str, Any]] = None,
    ) -> int:
        """
        Remove memories by id or by filter (project/type/run_id/tag).
        Returns number of items removed. Admin-only.
        """
        to_remove: set[str] = set()
        if ids:
            to_remove.update(i for i in ids if isinstance(i, str) and i.strip())
        if filters:
            matched = self._filter_items(filters)
            to_remove.update(r.id for r in matched)
        before = len(self._items)
        self._items = [r for r in self._items if r.id not in to_remove]
        return before - len(self._items)
