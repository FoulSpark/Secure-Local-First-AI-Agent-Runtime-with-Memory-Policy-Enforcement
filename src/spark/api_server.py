# =========================
# src/spark/api_server.py
# Phase 3 + Lifespan + Memory (in-memory + mem0 switch)
# =========================
# =========================
# src/spark/api_server.py
# Phase 3 + Lifespan + Memory (in-memory + mem0 switch)
# =========================

from __future__ import annotations

import json
import os
import secrets
import hashlib
import threading
import time
import uuid
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Any, Optional

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request, Body, Response
from fastapi.responses import JSONResponse
from fastapi.responses import HTMLResponse
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field, field_validator
from pathlib import Path

from .config import load_settings
from .logging import log_jsonl
from .security.risk_scan import scan as risk_scan
from .services.agent_runner import (
    AgentPolicy,
    _ensure_attempts_table,
    _now,
    parse_artifacts_from_stdout,
    _save_attempt,
    _save_run,
    classify_warnings,
    execute_python,
    get_attempt,
    get_attempts,
    get_last_needs_approval,
    get_ranked_attempts,
    get_run,
    list_runs,
    policy_allows,
)
from .services.codegen_deterministic import DeterministicCodegen
from .services.codegen_gemini import GeminiCodegen
from .services.prompt_rewriter_gemini import rewrite_prompt_if_enabled
from .services.monitor import MonitorService
from .services.summarizer_gemini import GeminiSummarizer
from .storage.observer_events import ensure_context_events_table, fetch_last_event, fetch_last_events
from .storage.nudge_suggestions import (
    NudgeSuggestion,
    ensure_nudge_suggestions_table,
    fetch_suggestions,
    insert_nudge_suggestion,
    mark_suggestions_seen,
)
from .storage.blocks import fetch_blocks_for_day, fetch_last_blocks
from .storage.db import connect
from .storage.events import upsert_daily_summary

# Memory
from .services.memory.base import MemoryService
from .services.memory.dedupe import DedupeMemoryService
from .services.memory.in_memory import InMemoryMemoryService

# NOTE: keep ensure_db_schema import near top; used in helpers
from spark.services.agent_runner import ensure_db_schema


# -------------------------
# Canonical statuses
# -------------------------
STATUS_NEEDS = "needs_approval"
STATUS_QUEUED = "queued"
STATUS_RUNNING = "running"
STATUS_SUCCESS = "success"
STATUS_FAILED = "failed"
STATUS_CANCELED = "canceled"
STATUS_BLOCKED = "policy_blocked"  # sandbox violation OR non-approvable precheck


# -------------------------
# Helpers: time + TTL grants
# -------------------------
def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _utc_plus_minutes_iso(minutes: int) -> str:
    return (datetime.now(timezone.utc) + timedelta(minutes=minutes)).isoformat()


def _safe_workspace_path(rel: str) -> Path:
    rel = (rel or "").strip().lstrip("/\\")
    ws = Path(getattr(STATE.settings, "workspace_dir", os.getenv("WORKSPACE_DIR", "workspace")) or "workspace")
    base = (Path.cwd() / ws).resolve()
    target = (base / rel).resolve()
    if base not in target.parents and target != base:
        raise HTTPException(status_code=400, detail="invalid_path")
    return target


def _ensure_grants_table(conn) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS capability_grants (
          id INTEGER PRIMARY KEY AUTOINCREMENT,
          capability TEXT NOT NULL,
          granted_ts TEXT NOT NULL,
          expires_ts TEXT NOT NULL,
          scope TEXT NOT NULL DEFAULT 'workspace',
          scope_value TEXT,
          reason TEXT
        );
        """
    )


def _ui_js_source() -> str:
    return r"""
async function _readResponseBody(r){
  const ct = (r.headers && r.headers.get && (r.headers.get('content-type') || '')) || '';
  try {
    if (ct.toLowerCase().includes('application/json')) {
      const j = await r.json();
      return JSON.stringify(j, null, 2);
    }
  } catch (e) {}
  try {
    return await r.text();
  } catch (e) {
    return String(e);
  }
}

function escapeHtml(s){
  const t = String(s == null ? '' : s);
  return t
    .replaceAll('&', '&amp;')
    .replaceAll('<', '&lt;')
    .replaceAll('>', '&gt;')
    .replaceAll('"', '&quot;')
    .replaceAll("'", '&#039;');
}

function openModal(id){
  const m = document.getElementById(id);
  if(!m) return;
  m.style.display = 'block';
}

function closeModal(id){
  const m = document.getElementById(id);
  if(!m) return;
  m.style.display = 'none';
}

async function showRunHistory(){
  try{
    const resp = await fetch('/agent/runs?limit=50');
    const data = await resp.json();
    const items = (data && data.items) ? data.items : [];
    const box = document.getElementById('historyBody');
    if(!box) return;
    box.innerHTML = '';

    if(!items.length){
      box.textContent = 'No history yet.';
    } else {
      for(const it of items){
        const wrap = document.createElement('div');
        wrap.style.border = '1px solid rgba(255,255,255,0.10)';
        wrap.style.borderRadius = '12px';
        wrap.style.padding = '10px';
        wrap.style.marginBottom = '10px';
        wrap.style.background = 'rgba(15,23,42,0.78)';

        const head = document.createElement('div');
        head.style.display = 'flex';
        head.style.justifyContent = 'space-between';
        head.style.gap = '10px';

        const left = document.createElement('div');
        left.style.flex = '1';
        left.innerHTML = `<div style="font-weight:600;color:#f5f7ff">${escapeHtml(it.run_id || '')}</div>` +
                         `<div style="color:#a0a4b8;font-size:12px">${escapeHtml(it.created_ts || '')}</div>`;

        const right = document.createElement('div');
        right.innerHTML = `<div style="font-weight:600;color:#f5f7ff">${escapeHtml(it.status || '')}</div>` +
                          `<div style="color:#a0a4b8;font-size:12px">attempt: ${escapeHtml(String(it.attempt != null ? it.attempt : ''))}</div>`;

        head.appendChild(left);
        head.appendChild(right);
        wrap.appendChild(head);

        const prompt = document.createElement('pre');
        prompt.style.whiteSpace = 'pre-wrap';
        prompt.style.marginTop = '8px';
        prompt.style.background = 'rgba(2,6,23,0.75)';
        prompt.style.border = '1px solid rgba(255,255,255,0.10)';
        prompt.style.color = '#f5f7ff';
        prompt.style.borderRadius = '8px';
        prompt.style.padding = '8px';
        prompt.textContent = (it.prompt || '').trim();
        wrap.appendChild(prompt);

        const result = document.createElement('pre');
        result.style.whiteSpace = 'pre-wrap';
        result.style.marginTop = '8px';
        result.style.background = 'rgba(2,6,23,0.92)';
        result.style.color = '#f5f7ff';
        result.style.borderRadius = '8px';
        result.style.padding = '8px';

        const out = (it.stdout || '').trim();
        const err = (it.stderr || '').trim();
        const e = (it.error || '').trim();
        let text = '';
        if(e) text += `error: ${e}\n`;
        if(out) text += `stdout:\n${out}\n`;
        if(err) text += `stderr:\n${err}\n`;
        result.textContent = text.trim() || '(no output)';
        wrap.appendChild(result);

        box.appendChild(wrap);
      }
    }

    openModal('historyModal');
  }catch(e){
    alert('Failed to load history: ' + e);
  }
}

// Only the latest run should be allowed to update the UI.
// This prevents old polls (from previous clicks) overwriting the output.
window.__sparkCurrentRunId = window.__sparkCurrentRunId || null;

function _extractArtifactPath(text) {
  try {
    const m = String(text || '').match(/^ARTIFACT:\s*(.+)\s*$/m);
    return m ? (m[1] || '').trim() : '';
  } catch (e) {
    return '';
  }
}

function _normalizeArtifactPath(p) {
  p = String(p || '').trim();
  p = p.replace(/\\\\/g, '/');
  p = p.replace(new RegExp('^\\.\\/'), '');
  p = p.replace(new RegExp('^workspace[/]+'), '');
  return p;
}

function _renderArtifactLinks(paths) {
  const box = document.getElementById('artifact');
  if (!box) return;
  const arr = Array.isArray(paths) ? paths.filter(Boolean) : [];
  if (!arr.length) {
    box.innerHTML = '';
    box.style.display = 'none';
    return;
  }
  box.style.display = 'block';
  box.innerHTML = '';
  arr.forEach(function(p) {
    p = _normalizeArtifactPath(p);
    if (!p) return;
    const url = '/workspace/file?path=' + encodeURIComponent(p);
    const a = document.createElement('a');
    a.href = url;
    a.target = '_blank';
    a.rel = 'noopener noreferrer';
    a.textContent = 'Open: ' + p;
    a.style.marginRight = '12px';
    box.appendChild(a);
  });
}

async function _pollRunStatus(runId) {
  const out = document.getElementById('out');
  const statusEl = document.getElementById('status-pill');
  let attempts = 0;
  const maxAttempts = 600; // Poll for 10 minutes

  const poll = async () => {
    if (attempts >= maxAttempts) {
      statusEl.textContent = "timeout";
      out.textContent += "\n\n// Polling timed out. Check the worker or try again.";
      return;
    }
    attempts++;

    try {
      const r = await fetch('/agent/status/' + runId);
      if (!r.ok) return; // Keep polling on 404/500
      
      const j = await r.json();
      // Statuses that mean it's done or needs input
      const terminal = ['success', 'failed', 'done', 'canceled', 'error', 'needs_approval', 'blocked', 'policy_blocked'];
      
      if (terminal.includes(j.status)) {
        // Ignore stale poll results.
        if (window.__sparkCurrentRunId && window.__sparkCurrentRunId !== runId) {
          return;
        }
        out.textContent = JSON.stringify(j, null, 2);
        statusEl.textContent = j.status;

        const arts = (j.artifacts && Array.isArray(j.artifacts) && j.artifacts.length) ? j.artifacts : (_extractArtifactPath(j.stdout || '') ? [_extractArtifactPath(j.stdout || '')] : []);
        _renderArtifactLinks(arts);

        const blockedSection = document.getElementById('blocked-code-section');
        const blockedPre = document.getElementById('blocked-code');
        if (blockedSection && blockedPre) {
          const code = (j.generated_code || '').trim();
          if (code && (j.status === 'policy_blocked' || j.status === 'failed')) {
            blockedSection.style.display = 'block';
            blockedPre.textContent = j.generated_code;
            blockedSection.querySelector('.blocked-code-label').textContent = j.status === 'policy_blocked' ? 'Generated code (blocked)' : 'Generated code (failed)';
          } else {
            blockedSection.style.display = 'none';
            blockedPre.textContent = '';
          }
        }
        
        if (j.status === "needs_approval") {
          // Handle needs_approval UI (buttons etc)
          _showApprovalUI(j);
        }
        return; // Stop polling
      }
      
      // Still running/queued
      statusEl.textContent = j.status || "running";
      setTimeout(poll, 1000);
    } catch (e) {
      setTimeout(poll, 1000);
    }
  };
  
  setTimeout(poll, 1000);
}

function _showApprovalUI(j) {
  const out = document.getElementById('out');
  const runId = j.run_id;
  out.textContent += "\n\n// Needs approval:";
  out.textContent += "\n// - Missing capabilities: " + (j.missing_capabilities || []).join(", ");
  out.textContent += "\n// - Grant capabilities above, then click Resume.";
  
  const btn = document.getElementById('btn-resume');
  if (btn) { btn.style.display = 'inline-flex'; btn.dataset.runId = runId; }

  const capsBox = document.getElementById('missing-caps');
  const grantBtn = document.getElementById('btn-grant-missing');
  if (capsBox) {
    const miss = (j.missing_capabilities || []).filter(Boolean);
    capsBox.innerHTML = "";
    if (miss.length) {
      miss.forEach((cap) => {
        const b = document.createElement('button');
        b.className = 'secondary';
        b.textContent = 'Grant ' + cap;
        b.onclick = async () => {
          await grantCap(cap);
          await listCaps();
        };
        capsBox.appendChild(b);
      });
      if (grantBtn) {
        grantBtn.style.display = 'inline-flex';
        grantBtn.dataset.missing = JSON.stringify(miss);
      }
    } else {
      if (grantBtn) grantBtn.style.display = 'none';
    }
  }
}

async function runAgent(candidates = 1){
  const prompt = document.getElementById('prompt').value;
  const out = document.getElementById('out');
  const statusEl = document.getElementById('status-pill');
  if (!prompt.trim()) {
    out.textContent = "// Please enter a prompt before running.";
    return;
  }
  
  // CLEAR STALE DATA
  statusEl.textContent = "running";
  out.textContent = "// Starting new run...\n// Sending /agent/run ...";
  const blockedSection = document.getElementById('blocked-code-section');
  if (blockedSection) blockedSection.style.display = 'none';

  _renderArtifactLinks([]);
  
  const btn = document.getElementById('btn-resume');
  if (btn) btn.style.display = 'none';
  const capsBox = document.getElementById('missing-caps');
  if (capsBox) capsBox.innerHTML = "";
  const grantBtn = document.getElementById('btn-grant-missing');
  if (grantBtn) grantBtn.style.display = 'none';

  try {
    const r = await fetch('/agent/run', {
      method: 'POST',
      headers: {'Content-Type':'application/json'},
      body: JSON.stringify({prompt, candidates})
    });
    if (!r.ok) {
      const body = await _readResponseBody(r);
      out.textContent = "// /agent/run failed\n" + "// HTTP " + r.status + " " + (r.statusText || "") + "\n\n" + body;
      statusEl.textContent = "error";
      return;
    }
    const j = await r.json();
    out.textContent = JSON.stringify(j, null, 2);
    
    const runId = j.run_id;
    if (runId) {
      window.__sparkCurrentRunId = runId;
      _pollRunStatus(runId);
    }
  } catch (e) {
    statusEl.textContent = "error";
    out.textContent = "// Error calling /agent/run:\n" + e;
  }
}

async function runAgentMulti(n){ return runAgent(n || 3); }

async function resumeRun(){
  const btn = document.getElementById('btn-resume');
  const runId = btn && btn.dataset.runId;
  if (!runId) return;
  const out = document.getElementById('out');
  const statusEl = document.getElementById('status-pill');
  statusEl.textContent = "resuming";
  out.textContent = "// Calling /agent/resume/" + runId + " ...";
  try {
    const r = await fetch('/agent/resume/' + runId, { method: 'POST' });
    if (!r.ok) {
      const body = await _readResponseBody(r);
      out.textContent = "// /agent/resume failed\n" + "// HTTP " + r.status + " " + (r.statusText || "") + "\n\n" + body;
      statusEl.textContent = "error";
      return;
    }
    const j = await r.json();
    out.textContent = JSON.stringify(j, null, 2);
    statusEl.textContent = j.status || "done";
    if (btn) btn.style.display = 'none';

    // If resume transitioned back into queued/running, restart polling.
    if (runId) {
      window.__sparkCurrentRunId = runId;
      _pollRunStatus(runId);
    }
  } catch (e) {
    statusEl.textContent = "error";
    out.textContent = "// Error: " + e;
  }
}

async function grantCap(capability) {
  const out = document.getElementById('side-out');
  if (out) out.textContent = "// Granting capability: " + capability + " ...";
  try {
    const r = await fetch('/capabilities/grant', {
      method: 'POST',
      headers: {'Content-Type':'application/json'},
      body: JSON.stringify({capability: capability, ttl_minutes: 30, reason: 'ui'})
    });
    if (!r.ok) {
      const body = await _readResponseBody(r);
      if (out) out.textContent = "// /capabilities/grant failed\n" + "// HTTP " + r.status + " " + (r.statusText || "") + "\n\n" + body;
      return false;
    }
    if (out) out.textContent = "// Granted: " + capability;
    return true;
  } catch (e) {
    if (out) out.textContent = "// Error granting capability:\n" + e;
    return false;
  }
}

async function grantMissing() {
  const grantBtn = document.getElementById('btn-grant-missing');
  const missRaw = grantBtn && grantBtn.dataset.missing;
  let miss = [];
  try { miss = JSON.parse(missRaw || '[]') || []; } catch (e) { miss = []; }
  miss = (miss || []).filter(Boolean);
  if (!miss.length) {
    await listCaps();
    return;
  }

  for (const cap of miss) {
    await grantCap(cap);
  }
  await listCaps();
}

async function listCaps(){
  const out = document.getElementById('side-out');
  out.textContent = "// Fetching /capabilities ...";
  try {
    const r = await fetch('/capabilities');
    if (!r.ok) {
      const body = await _readResponseBody(r);
      out.textContent = "// /capabilities failed\n" + "// HTTP " + r.status + " " + (r.statusText || "") + "\n\n" + body;
      return;
    }
    const j = await r.json();
    out.textContent = JSON.stringify(j, null, 2);
  } catch (e) {
    out.textContent = "// Error calling /capabilities:\n" + e;
  }
}

async function showMemSummary(){
  const out = document.getElementById('side-out');
  out.textContent = "// Fetching /memory/stats ...";
  try {
    const r = await fetch('/memory/stats');
    if (!r.ok) {
      const body = await _readResponseBody(r);
      out.textContent = "// /memory/stats failed\n" + "// HTTP " + r.status + " " + (r.statusText || "") + "\n\n" + body;
      return;
    }
    const j = await r.json();
    out.textContent = JSON.stringify(j, null, 2);
  } catch (e) {
    out.textContent = "// Error: " + e;
  }
}

function switchTab(name) {
  const agentPanel = document.getElementById('panel-agent');
  const chatPanel = document.getElementById('panel-chat');
  const tabAgent = document.getElementById('tab-agent');
  const tabChat = document.getElementById('tab-chat');
  if (name === 'chat') {
    agentPanel.style.display = 'none';
    chatPanel.style.display = 'block';
    tabAgent.classList.remove('primary');
    tabChat.classList.add('primary');
    if (typeof _renderChatMessages === 'function') _renderChatMessages();
  } else {
    agentPanel.style.display = 'block';
    chatPanel.style.display = 'none';
    tabAgent.classList.add('primary');
    tabChat.classList.remove('primary');
  }
}

window.__chatMessages = window.__chatMessages || [];

function _renderChatMessages() {
  const box = document.getElementById('chat-messages');
  if (!box) return;
  if (window.__chatMessages.length === 0) {
    box.textContent = '// Chat messages will appear here. Ask questions—the AI has context from your agent runs.';
    return;
  }
  let html = '';
  for (const m of window.__chatMessages) {
    const role = (m.role || 'user').toLowerCase();
    const content = escapeHtml((m.content || '').trim());
    const cls = role === 'user' ? 'user-msg' : 'assistant-msg';
    const label = role === 'user' ? 'You' : 'Assistant';
    html += '<div style="margin-bottom:12px;padding:8px;border-radius:8px;background:' + (role === 'user' ? 'rgba(79,70,229,0.15)' : 'rgba(15,23,42,0.9)') + ';border:1px solid var(--border-subtle);">';
    html += '<div style="font-weight:600;color:var(--fg-muted);font-size:0.75rem;margin-bottom:4px;">' + escapeHtml(label) + '</div>';
    html += '<div style="white-space:pre-wrap;word-break:break-word;">' + content + '</div></div>';
  }
  box.innerHTML = html;
  box.scrollTop = box.scrollHeight;
}

async function sendChat() {
  const input = document.getElementById('chat-input');
  const msg = (input && input.value || '').trim();
  if (!msg) return;
  window.__chatMessages.push({ role: 'user', content: msg });
  input.value = '';
  _renderChatMessages();
  try {
    const r = await fetch('/chat', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ messages: window.__chatMessages.slice(0, -1), message: msg })
    });
    const j = await r.json();
    if (!r.ok) throw new Error(j.detail || j.error || 'Chat failed');
    window.__chatMessages.push({ role: 'assistant', content: j.reply || '' });
  } catch (e) {
    window.__chatMessages.push({ role: 'assistant', content: 'Error: ' + (e.message || String(e)) });
  }
  _renderChatMessages();
}

window.runAgent = runAgent;
window.runAgentMulti = runAgentMulti;
window.showRunHistory = showRunHistory;
window.resumeRun = resumeRun;
window.grantCap = grantCap;
window.grantMissing = grantMissing;
window.listCaps = listCaps;
window.showMemSummary = showMemSummary;
window.switchTab = switchTab;
window.sendChat = sendChat;
"""


def _ensure_worker_heartbeats_table(conn) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS worker_heartbeats (
          worker_id TEXT PRIMARY KEY,
          last_seen_ts TEXT NOT NULL,
          pid INTEGER,
          hostname TEXT,
          version TEXT,
          meta_json TEXT
        );
        """
    )


def _ensure_job_queue_table(conn) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS job_queue (
          job_id TEXT PRIMARY KEY,
          run_id TEXT NOT NULL,
          status TEXT NOT NULL,
          idempotency_key TEXT UNIQUE,
          payload_json TEXT NOT NULL,
          created_ts TEXT NOT NULL,
          started_ts TEXT,
          finished_ts TEXT,
          locked_by TEXT,
          locked_ts TEXT,
          lock_token TEXT,
          cancel_requested INTEGER NOT NULL DEFAULT 0,
          last_error TEXT
        );
        """
    )

    # Safe migrations for legacy DBs: add missing columns.
    try:
        cols = {r[1] for r in conn.execute("PRAGMA table_info(job_queue)").fetchall()}
        if "idempotency_key" not in cols:
            conn.execute("ALTER TABLE job_queue ADD COLUMN idempotency_key TEXT")
        if "payload_json" not in cols:
            conn.execute("ALTER TABLE job_queue ADD COLUMN payload_json TEXT")
        if "created_ts" not in cols:
            conn.execute("ALTER TABLE job_queue ADD COLUMN created_ts TEXT")
        if "started_ts" not in cols:
            conn.execute("ALTER TABLE job_queue ADD COLUMN started_ts TEXT")
        if "finished_ts" not in cols:
            conn.execute("ALTER TABLE job_queue ADD COLUMN finished_ts TEXT")
        if "locked_by" not in cols:
            conn.execute("ALTER TABLE job_queue ADD COLUMN locked_by TEXT")
        if "locked_ts" not in cols:
            conn.execute("ALTER TABLE job_queue ADD COLUMN locked_ts TEXT")
        if "lock_token" not in cols:
            conn.execute("ALTER TABLE job_queue ADD COLUMN lock_token TEXT")
        if "cancel_requested" not in cols:
            conn.execute("ALTER TABLE job_queue ADD COLUMN cancel_requested INTEGER NOT NULL DEFAULT 0")
        if "last_error" not in cols:
            conn.execute("ALTER TABLE job_queue ADD COLUMN last_error TEXT")

        # Ensure legacy rows have required values so worker/API assumptions hold.
        # We avoid adding NOT NULL constraints via ALTER TABLE (SQLite limitation).
        conn.execute("UPDATE job_queue SET payload_json='{}' WHERE payload_json IS NULL")
        conn.execute("UPDATE job_queue SET created_ts='' WHERE created_ts IS NULL")
        conn.execute("UPDATE job_queue SET status='queued' WHERE status IS NULL OR status='' ")
        conn.execute("UPDATE job_queue SET cancel_requested=0 WHERE cancel_requested IS NULL")

        # One-time status vocabulary cleanup (queue status != run status)
        try:
            conn.execute("UPDATE job_queue SET status='needs' WHERE status='needs_approval'")
            conn.execute("UPDATE job_queue SET status='blocked' WHERE status='policy_blocked'")
        except Exception:
            pass
    except Exception:
        pass

    # Enforce idempotency uniqueness (NULL allowed) even on legacy DBs where
    # column might exist without a UNIQUE constraint.
    try:
        conn.execute(
            """
            CREATE UNIQUE INDEX IF NOT EXISTS uq_job_queue_idempotency_key
            ON job_queue(idempotency_key)
            WHERE idempotency_key IS NOT NULL AND idempotency_key != '';
            """
        )
    except Exception:
        pass

    conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_job_queue_status_locked
        ON job_queue(status, locked_ts);
        """
    )
    conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_job_queue_run
        ON job_queue(run_id);
        """
    )


def _ensure_memory_review_queue_table(conn) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS memory_review_queue (
          id TEXT PRIMARY KEY,
          created_ts TEXT NOT NULL,
          project TEXT NOT NULL,
          type TEXT NOT NULL,
          run_id TEXT NOT NULL,
          text TEXT NOT NULL,
          metadata_json TEXT NOT NULL,
          score INTEGER NOT NULL DEFAULT 0,
          reason TEXT NOT NULL DEFAULT '',
          status TEXT NOT NULL,
          reviewed_ts TEXT,
          reviewer TEXT
        );
        """
    )
    conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_memory_review_status_created
        ON memory_review_queue(status, created_ts DESC);
        """
    )
    conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_memory_review_project_type_created
        ON memory_review_queue(project, type, created_ts DESC);
        """
    )
    conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_memory_review_run
        ON memory_review_queue(run_id);
        """
    )


def _review_enqueue(*, project: str, mem_type: str, run_id: str, text: str, metadata: dict[str, Any], score: int = 0, reason: str = "") -> str:
    qid = uuid.uuid4().hex[:12]
    created_ts = _utc_now_iso()
    try:
        norm_text, norm_md = _normalize_memory(run_id=run_id, text=text, metadata=(metadata or {}))
    except Exception:
        norm_text = (text or "").strip()
        norm_md = dict(metadata or {})

    # Do not trust caller-provided project/type fields. Persist normalized values.
    proj = str(norm_md.get("project") or project or "").strip() or (project or "").strip() or _mem_project()
    mtype = str(norm_md.get("type") or mem_type or "").strip() or (mem_type or "").strip() or "rule"
    norm_md["project"] = proj
    norm_md["type"] = mtype
    norm_md["run_id"] = (str(norm_md.get("run_id") or run_id or "").strip())

    md_json = json.dumps(norm_md or {})
    with db() as conn:
        ensure_db_schema(conn)
        _ensure_memory_review_queue_table(conn)
        conn.execute(
            """
            INSERT INTO memory_review_queue (id, created_ts, project, type, run_id, text, metadata_json, score, reason, status, reviewed_ts, reviewer)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', NULL, NULL)
            """,
            (qid, created_ts, proj, mtype, str(norm_md.get("run_id") or run_id or ""), norm_text or "", md_json, int(score or 0), reason or ""),
        )
        conn.commit()
    log_jsonl(
        "logs/audit.jsonl",
        {"type": "memory.review.enqueue", "id": qid, "run_id": run_id, "mem_type": mem_type, "score": int(score or 0), "reason": reason or ""},
    )
    return qid


def _review_list(
    *,
    status: str = "pending",
    project: Optional[str] = None,
    mem_type: Optional[str] = None,
    limit: int = 50,
    offset: int = 0,
) -> list[dict[str, Any]]:
    status = (status or "pending").strip().lower()
    if status not in {"pending", "approved", "rejected"}:
        status = "pending"

    clauses: list[str] = ["status = ?"]
    params: list[Any] = [status]
    if isinstance(project, str) and project.strip():
        clauses.append("project = ?")
        params.append(project.strip())
    if isinstance(mem_type, str) and mem_type.strip():
        clauses.append("type = ?")
        params.append(mem_type.strip())

    where = " AND ".join(clauses)
    with db() as conn:
        ensure_db_schema(conn)
        _ensure_memory_review_queue_table(conn)
        rows = conn.execute(
            f"""
            SELECT id, created_ts, project, type, run_id, text, metadata_json, score, reason, status, reviewed_ts, reviewer
            FROM memory_review_queue
            WHERE {where}
            ORDER BY created_ts DESC
            LIMIT ? OFFSET ?
            """,
            [*params, int(limit), int(offset)],
        ).fetchall()

    out: list[dict[str, Any]] = []
    for r in rows:
        out.append(
            {
                "id": r[0],
                "created_ts": r[1],
                "project": r[2],
                "type": r[3],
                "run_id": r[4],
                "text": r[5],
                "metadata": json.loads(r[6] or "{}"),
                "score": int(r[7] or 0),
                "reason": r[8] or "",
                "status": r[9],
                "reviewed_ts": r[10],
                "reviewer": r[11],
            }
        )
    return out


def _review_get_items(ids: list[str]) -> list[dict[str, Any]]:
    ids = [i.strip() for i in (ids or []) if isinstance(i, str) and i.strip()]
    if not ids:
        return []
    placeholders = ",".join(["?"] * len(ids))
    with db() as conn:
        ensure_db_schema(conn)
        _ensure_memory_review_queue_table(conn)
        rows = conn.execute(
            f"""
            SELECT id, created_ts, project, type, run_id, text, metadata_json, score, reason, status
            FROM memory_review_queue
            WHERE id IN ({placeholders})
            """,
            ids,
        ).fetchall()
    out: list[dict[str, Any]] = []
    for r in rows:
        out.append(
            {
                "id": r[0],
                "created_ts": r[1],
                "project": r[2],
                "type": r[3],
                "run_id": r[4],
                "text": r[5],
                "metadata": json.loads(r[6] or "{}"),
                "score": int(r[7] or 0),
                "reason": r[8] or "",
                "status": r[9],
            }
        )
    return out


def _review_set_status(*, ids: list[str], status: str, reviewer: str = "operator", reason: str = "") -> int:
    ids = [i.strip() for i in (ids or []) if isinstance(i, str) and i.strip()]
    if not ids:
        return 0
    status = (status or "").strip().lower()
    if status not in {"approved", "rejected"}:
        return 0
    reviewed_ts = _utc_now_iso()
    placeholders = ",".join(["?"] * len(ids))
    with db() as conn:
        ensure_db_schema(conn)
        _ensure_memory_review_queue_table(conn)
        cur = conn.execute(
            f"""
            UPDATE memory_review_queue
            SET status = ?, reviewed_ts = ?, reviewer = ?, reason = CASE WHEN ? != '' THEN ? ELSE reason END
            WHERE id IN ({placeholders})
            """,
            [status, reviewed_ts, reviewer or "operator", reason or "", reason or "", *ids],
        )
        conn.commit()
        return int(cur.rowcount or 0)


def _has_grant_for_cap(conn, cap: str, now_iso: str) -> bool:
    """Check if cap is granted. workspace_fs accepts fs grant for backward compat."""
    ok = _has_valid_grant(conn, cap, now_iso)
    if not ok and cap == "workspace_fs":
        ok = _has_valid_grant(conn, "fs", now_iso)
    return ok


def _has_valid_grant(conn, capability: str, now_iso: str) -> bool:
    row = conn.execute(
        """
        SELECT 1 FROM capability_grants
        WHERE capability = ? AND expires_ts > ?
        ORDER BY expires_ts DESC
        LIMIT 1
        """,
        (capability, now_iso),
    ).fetchone()
    return row is not None


def _list_active_grants(conn, now_iso: str) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT capability, granted_ts, expires_ts, scope, scope_value, reason
        FROM capability_grants
        WHERE expires_ts > ?
        ORDER BY expires_ts ASC
        """,
        (now_iso,),
    ).fetchall()

    out: list[dict[str, Any]] = []
    for r in rows:
        out.append(
            {
                "capability": r[0],
                "granted_ts": r[1],
                "expires_ts": r[2],
                "scope": r[3],
                "scope_value": r[4],
                "reason": r[5],
            }
        )
    return out


def _as_comment_block(text: str) -> str:
    t = (text or "").strip()
    if not t:
        return ""
    lines = t.splitlines()
    return "\n".join("# " + ln for ln in lines) + "\n"


def _ensure_main_called(code: str) -> str:
    c = code or ""
    if "def _main" in c and "__name__" not in c and "_main()" not in c:
        c = c.rstrip() + "\n\nif __name__ == \"__main__\":\n    _main()\n"
    return c


def _ci_mode() -> bool:
    """
    True when we must never call external services.
    Works for GitHub Actions, GitLab CI, local pytest, etc.
    """
    v = (os.getenv("CI") or "").strip().lower()
    if v in {"1", "true", "yes", "on"}:
        return True
    if os.getenv("PYTEST_CURRENT_TEST"):
        return True
    return False


def _tokenize_for_rank(text: str) -> set[str]:
    t = (text or "").lower()
    for ch in "()[]{}:,.;\"'\\/\n\t\r":
        t = t.replace(ch, " ")
    parts = [p for p in t.split(" ") if p]
    return {p for p in parts if len(p) >= 3}


def _memory_rank_hint(prompt: str, *, top_k: int = 5) -> dict[str, Any]:
    """
    Deterministic memory signal:
      - success_hits: # of similar success memories
      - failure_hits: # of similar failure memories
      - rule_hits:    # of rules (global)
    """
    svc = STATE.memory
    proj = _mem_project()

    def _is_trivial_success_stdout(text: str) -> bool:
        t = (text or "").strip()
        if not t:
            return True
        if len(t) < 3:
            return True
        # numeric-only or single short token is usually not a durable pattern
        if t.replace("\n", "").strip().isdigit() and len(t) <= 10:
            return True
        low = t.lower().strip()
        if low in {"ok", "okay", "done", "success", "true", "false"}:
            return True
        return False
    if svc is None:
        return {"success_hits": 0, "failure_hits": 0, "rule_hits": 0}

    succ = svc.recall(prompt or "", top_k=top_k, filters={"project": proj, "type": "success"}) or []
    fail = svc.recall(prompt or "", top_k=top_k, filters={"project": proj, "type": "failure"}) or []
    rules = svc.recall("", top_k=top_k, filters={"project": proj, "type": "rule"}) or []

    return {"success_hits": len(succ), "failure_hits": len(fail), "rule_hits": len(rules)}


def _candidate_plan(prompt: str, mem_context: str, candidates_n: int) -> list[dict[str, str]]:
    """
    Returns a list of candidate plans:
      [{ "strategy": "...", "effective_prompt": "..."}, ...]
    """
    base = prompt or ""
    mc = (mem_context or "").strip()
    has_mem = bool(mc)

    hint = _memory_rank_hint(prompt)

    plans: list[dict[str, str]] = []

    if has_mem:
        eff = (
            f"{mc}\n"
            f"STRATEGY: MEMORY_FIRST. Follow RULES strictly. Avoid patterns in FAILURES. Reuse patterns in SUCCESSES.\n"
            f"USER PROMPT:\n{base}"
        )
        plans.append({"strategy": "memory_first", "effective_prompt": eff})

    eff = (
        (f"{mc}\n" if has_mem else "")
        + "STRATEGY: MINIMAL_SAFE. Use simplest code. Avoid risky imports. Always print a visible output.\n"
        + f"USER PROMPT:\n{base}"
    )
    plans.append({"strategy": "minimal_safe", "effective_prompt": eff})

    eff = (
        (f"{mc}\n" if has_mem else "")
        + "STRATEGY: DEFENSIVE. Validate inputs. Handle errors. Always print a visible output.\n"
        + f"USER PROMPT:\n{base}"
    )
    plans.append({"strategy": "defensive", "effective_prompt": eff})

    if hint.get("failure_hits", 0) > 0:
        eff = (
            f"{mc}\n"
            "STRATEGY: AVOID_FAILURES. Explicitly avoid patterns that previously failed.\n"
            f"USER PROMPT:\n{base}"
        )
        plans.append({"strategy": "avoid_failures", "effective_prompt": eff})

    seen = set()
    uniq: list[dict[str, str]] = []
    for p in plans:
        if p["strategy"] in seen:
            continue
        seen.add(p["strategy"])
        uniq.append(p)

    out = []
    i = 0
    while len(out) < candidates_n:
        out.append(uniq[i % len(uniq)])
        i += 1
    return out


def get_winner_attempt(conn, run_id: str) -> Optional[dict[str, Any]]:
    """
    Winner = highest candidate_score, tie-break by:
      1) higher candidate_score
      2) status preference: success > failed > needs_approval > policy_blocked
      3) lower attempt (earlier is better)
      4) lower candidate (stable)
      5) lower candidate_attempt (stable)
    """
    ensure_db_schema(conn)

    cur = conn.execute(
        """
        SELECT *
        FROM agent_attempts
        WHERE run_id = ?
        ORDER BY
          candidate_score DESC,
          CASE status
            WHEN 'success' THEN 4
            WHEN 'failed' THEN 3
            WHEN 'needs_approval' THEN 2
            WHEN 'policy_blocked' THEN 1
            ELSE 0
          END DESC,
          attempt ASC,
          candidate ASC,
          candidate_attempt ASC
        LIMIT 1
        """,
        (run_id,),
    )
    row = cur.fetchone()
    if not row:
        return None
    cols = [d[0] for d in cur.description]
    return dict(zip(cols, row))


def parse_outcome_reason(raw: Any) -> tuple[dict, str]:
    if not raw:
        return {}, ""
    try:
        d = json.loads(raw) if isinstance(raw, str) else raw
    except Exception:
        return {}, ""
    if not isinstance(d, dict):
        return {}, ""
    primary = str(d.get("primary") or "")
    return d, primary


def _grant_capability(conn, capability: str, ttl_minutes: int, reason: str = "") -> dict[str, Any]:
    ttl_minutes = int(ttl_minutes or 30)
    ttl_minutes = max(1, min(ttl_minutes, 120))

    granted_ts = _utc_now_iso()
    expires_ts = _utc_plus_minutes_iso(ttl_minutes)

    conn.execute(
        """
        INSERT INTO capability_grants (capability, granted_ts, expires_ts, scope, scope_value, reason)
        VALUES (?, ?, ?, 'workspace', NULL, ?)
        """,
        (capability, granted_ts, expires_ts, reason or ""),
    )
    return {
        "capability": capability,
        "granted_ts": granted_ts,
        "expires_ts": expires_ts,
        "ttl_minutes": ttl_minutes,
    }


def _revoke_capability(conn, capability: str) -> None:
    conn.execute("DELETE FROM capability_grants WHERE capability = ?", (capability,))


def _revoke_all(conn) -> None:
    conn.execute("DELETE FROM capability_grants")


def _approvable_needs(needs_full: dict) -> dict[str, bool]:
    needs_full = needs_full or {}
    # Back-compat: treat workspace_fs as a filesystem need exposed as "fs".
    fs_needed = bool(needs_full.get("fs") or needs_full.get("workspace_fs"))
    return {
        "network": bool(needs_full.get("network", False)),
        "fs": fs_needed,
        "delete": bool(needs_full.get("delete", False)),
        "git": bool(needs_full.get("git", False)),
        "shell": bool(needs_full.get("shell", False)),
    }


def _needs_to_caps(needs: dict) -> list[str]:
    caps: list[str] = []
    if needs.get("workspace_fs") or needs.get("fs"):
        caps.append("workspace_fs")
    if needs.get("network"):
        caps.append("network")
    if needs.get("delete"):
        caps.append("delete")
    if needs.get("git"):
        caps.append("git")
    if needs.get("shell"):
        caps.append("shell")
    return caps


def _approvals_from_needs(needs: dict) -> dict[str, bool]:
    out = {k: bool(needs.get(k)) for k in ("network", "workspace_fs", "delete", "git", "shell")}
    if needs.get("fs"):
        out["workspace_fs"] = True
    return out


def _expand_missing_caps_for_compat(missing: list[str]) -> list[str]:
    """
    Backwards-compatible view of missing capabilities.

    - Internal gating uses \"workspace_fs\" as the canonical capability.
    - Older tests and UIs expect \"fs\".
    - Expose BOTH when workspace_fs is required so clients can grant either.
    """
    if not missing:
        return []
    s = {str(c).strip() for c in missing if str(c).strip()}
    if "workspace_fs" in s:
        s.add("fs")
    return sorted(s)


def _allow_imports_from_approvals(approvals: dict[str, bool]) -> list[str]:
    allow_imports: list[str] = []
    if approvals.get("network"):
        allow_imports += ["requests", "urllib", "http", "socket"]
    if approvals.get("workspace_fs") or approvals.get("fs"):
        allow_imports += ["os", "pathlib", "sys"]  # sys needed by uuid, json, etc.
    if approvals.get("delete"):
        allow_imports += ["shutil", "os"]
    if approvals.get("shell"):
        allow_imports += ["subprocess", "os"]
    if approvals.get("git"):
        allow_imports += ["subprocess"]
    return allow_imports


def _artifacts_from_run(row: dict[str, Any]) -> list[str]:
    """Parse artifacts from run/attempt row (artifacts_json or stdout fallback)."""
    raw = row.get("artifacts_json")
    if isinstance(raw, str) and raw.strip():
        try:
            out = json.loads(raw)
            return list(out) if isinstance(out, list) else []
        except json.JSONDecodeError:
            pass
    if row.get("stdout"):
        return parse_artifacts_from_stdout(row["stdout"] or "")
    return []


def _no_stdout(stdout: str) -> bool:
    return not (stdout and stdout.strip())


# -------------------------
# App state
# -------------------------
@dataclass
class AppState:
    monitor: Optional[MonitorService] = None
    monitor_thread: Optional[threading.Thread] = None
    running: bool = False

    settings: Any = None
    db_path: str = ""
    ai: Any = None
    codegen: Any = None
    agent_policy: Optional[AgentPolicy] = None

    memory: Optional[MemoryService] = None
    memory_backend: str = ""
    memory_ok: bool = True
    memory_error: str = ""


STATE = AppState()


def _ensure_state_initialized() -> None:
    """Make STATE usable even when FastAPI lifespan hooks aren't running (tests/imports)."""
    from types import SimpleNamespace

    # Local import to avoid heavy dependency cost unless needed.
    # (Gemini is optional in some environments.)
    try:
        from .services.codegen_gemini import GeminiCodegen  # type: ignore
    except Exception:
        GeminiCodegen = None  # type: ignore

    if STATE.settings is None:
        try:
            STATE.settings = load_settings()
        except Exception:
            STATE.settings = SimpleNamespace(
                poll_interval_sec=int(os.getenv("POLL_INTERVAL_SEC", "5")),
                db_path=os.getenv("DB_PATH", os.getenv("SPARK_DB_PATH", "spark.db")),
                gemini_api_key=(os.getenv("GEMINI_API_KEY", "") or "").strip(),
                gemini_model=(os.getenv("GEMINI_MODEL", "gemini-2.5-flash") or "").strip(),
                risk_profile=(os.getenv("RISK_PROFILE", "safe") or "safe").strip().lower(),
                danger_ttl_minutes=int(os.getenv("DANGER_TTL_MINUTES", "10")),
                workspace_dir=os.getenv("WORKSPACE_DIR", "workspace"),
                mem_backend=os.getenv("MEM_BACKEND", "in_memory"),
                mem_project=os.getenv("MEM_PROJECT", "spark"),
                memory_admin_token=(
                    os.getenv("MEMORY_ADMIN_TOKEN")
                    or os.getenv("SPARK_ADMIN_TOKEN")
                    or os.getenv("ADMIN_TOKEN")
                    or ""
                ).strip(),
                min_block_sec=int(os.getenv("MIN_BLOCK_SEC", "10")),
                mem_dedupe_window_sec=int(os.getenv("MEM_DEDUPE_WINDOW_SEC", "3600")),
                mem0_api_key=os.getenv("MEM0_API_KEY", ""),
                mem0_base_url=os.getenv("MEM0_BASE_URL", ""),
                spark_admin_token=(os.getenv("SPARK_ADMIN_TOKEN") or os.getenv("ADMIN_TOKEN") or "").strip(),
                compat_success_prefix=(os.getenv("COMPAT_SUCCESS_PREFIX", "1") or "").strip().lower() not in {"0", "false", "no", "off"},
                auto_learn=True,
                auto_learn_min_score=int(os.getenv("AUTO_LEARN_MIN_SCORE", "800")),
                auto_learn_max_text_chars=int(os.getenv("AUTO_LEARN_MAX_TEXT_CHARS", "800")),
                max_retries=5,
            )
            try:
                STATE.db_path = getattr(STATE.settings, "db_path", STATE.db_path)
            except Exception:
                pass

    if os.getenv("TESTING", "0") == "1":
        if not isinstance(STATE.settings, SimpleNamespace):
            try:
                STATE.settings = SimpleNamespace(**STATE.settings.__dict__)
            except Exception:
                pass

    s = STATE.settings

    # Back-compat aliases for env naming.
    try:
        mb = (getattr(s, "mem_backend", "") or "").strip().lower()
        if mb in {"inmemory", "in-memory", "memory", "inmem", "in_memory"}:
            s.mem_backend = "in_memory"
        elif mb in {"mem0", "mem-0", "mem_0"}:
            s.mem_backend = "mem0"
    except Exception:
        pass

    # In tests, never touch external memory backends unless explicitly enabled.
    try:
        if os.getenv("TESTING", "0") == "1":
            mb = (getattr(s, "mem_backend", "") or "").strip().lower()
            parity = (os.getenv("MEM0_PARITY") or os.getenv("ALLOW_MEM0_IN_TESTS") or "").strip().lower() in {"1", "true", "yes", "on"}
            if mb == "mem0" and (not parity):
                s.mem_backend = "in_memory"
                log_jsonl("logs/audit.jsonl", {"type": "memory.mem0_disabled_in_tests", "reason": "TESTING=1 and MEM0_PARITY!=1"})
            elif mb != "mem0":
                s.mem_backend = "in_memory"
    except Exception:
        pass

    if not STATE.db_path:
        STATE.db_path = os.getenv("SPARK_DB_PATH") or getattr(s, "db_path", None) or "spark.db"

    if STATE.agent_policy is None:
        STATE.agent_policy = AgentPolicy(
            workspace_dir=getattr(s, "workspace_dir", os.getenv("WORKSPACE_DIR", "workspace")),
            timeout_sec=int(os.getenv("SPARK_TIMEOUT_SEC", "30")),
            max_retries=int(getattr(s, "max_retries", 5)),
            allow_network=False,
            allow_delete=False,
            allow_git=False,
            allow_shell=False,
        )

    if STATE.codegen is None:
        try:
            key = (getattr(STATE.settings, "gemini_api_key", "") or os.getenv("GEMINI_API_KEY") or "").strip()
            model = (getattr(STATE.settings, "gemini_model", "") or os.getenv("GEMINI_MODEL") or "gemini-2.5-flash").strip()
        except Exception:
            key = (os.getenv("GEMINI_API_KEY") or "").strip()
            model = (os.getenv("GEMINI_MODEL") or "gemini-2.5-flash").strip()

        testing = os.getenv("TESTING", "0") == "1"
        # In tests, always use DeterministicCodegen to avoid external calls / quotas.
        if (not testing) and key and GeminiCodegen is not None:
            STATE.codegen = GeminiCodegen(api_key=key, model=model)
        else:
            STATE.codegen = DeterministicCodegen()

    if STATE.memory is None:
        backend = InMemoryMemoryService()
        STATE.memory = DedupeMemoryService(backend)

    if not getattr(STATE, "memory_backend", ""):
        try:
            mb = (getattr(STATE.settings, "mem_backend", "") or "").strip().lower()
            if mb in {"mem0"}:
                STATE.memory_backend = "mem0"
            elif mb in {"in_memory", "inmemory", "in-memory"}:
                STATE.memory_backend = "in_memory"
            else:
                STATE.memory_backend = "unknown"
        except Exception:
            STATE.memory_backend = "unknown"


try:
    _ensure_state_initialized()
except Exception:
    pass


def db():
    return connect(STATE.db_path)


def _run_snapshot_from_attempt(row: dict[str, Any]) -> dict[str, Any]:
    """
    agent_runs table does NOT include per-attempt candidate fields.
    Build a safe snapshot dict containing only agent_runs columns.
    """
    arts = row.get("artifacts_json")
    if arts is None and row.get("stdout"):
        arts = json.dumps(parse_artifacts_from_stdout(row.get("stdout") or ""))
    if not isinstance(arts, str):
        arts = json.dumps(arts if arts else [])
    return {
        "run_id": row.get("run_id", ""),
        "created_ts": row.get("created_ts", _now()),
        "status": row.get("status", ""),
        "attempt": int(row.get("attempt") or 0),
        "cwd": row.get("cwd") or "",
        "prompt": row.get("prompt") or "",
        "code": row.get("code") or "",
        "warnings": row.get("warnings") or "[]",
        "approvals": row.get("approvals") or "{}",
        "stdout": row.get("stdout") or "",
        "stderr": row.get("stderr") or "",
        "error": row.get("error") or "",
        "artifacts_json": arts,
        # winner fields are added by _finalize_run (if schema supports them)
        "winner_candidate": row.get("winner_candidate"),
        "winner_score": row.get("winner_score"),
        "candidates_total": row.get("candidates_total"),
    }


def _persist(conn, row: dict[str, Any]) -> None:
    """
    Persist latest run snapshot (agent_runs) + attempt snapshot (agent_attempts)
    and commit ONCE to keep the DB state consistent.

    CRITICAL FIX:
      - _save_run must receive ONLY agent_runs columns, not candidate fields.
    """
    ensure_db_schema(conn)
    snap = _run_snapshot_from_attempt(row)
    _save_run(conn, snap)
    _save_attempt(conn, row)
    conn.commit()


def _persist_attempt_only(conn, row: dict[str, Any]) -> None:
    """
    Persist attempt snapshot ONLY (agent_attempts) and commit.
    Used for candidate exploration so agent_runs reflects the winner only.
    """
    ensure_db_schema(conn)
    _save_attempt(conn, row)
    conn.commit()


def _execute_agent_run_for_worker(*, conn, run_id: str, prompt: str, cwd: str, candidates: int) -> dict[str, Any]:
    """Execute a queued run inside a worker using the same internal semantics as the API.

    The worker owns leasing + queue status updates. This helper owns:
      - memory context + candidate planning
      - risk scanning + capability grant checks
      - execution + scoring + attempt persistence
      - winner finalization

    Returns: {status, stdout, stderr, error} from the latest run snapshot.
    """
    _ensure_state_initialized()
    ensure_db_schema(conn)

    run = get_run(conn, run_id) or {}
    base_prompt = str(prompt or run.get("prompt") or "")
    saved_cwd = (cwd or run.get("cwd") or "").strip()
    candidates_n = int(candidates or 1)
    candidates_n = max(1, min(candidates_n, 5))

    mem_ctx = ""
    try:
        mem_ctx = _memory_recall_context(base_prompt)
    except Exception:
        mem_ctx = ""

    plans = _candidate_plan(base_prompt, mem_ctx, candidates_n)

    attempt0 = int(run.get("attempt") or 0)

    all_rows: list[dict[str, Any]] = []

    scan_fn = None
    try:
        scan_fn = risk_scan  # type: ignore[name-defined]
    except Exception:
        scan_fn = None
    if scan_fn is None:
        from .security import risk_scan as _risk

        scan_fn = _risk.scan

    # Retry semantics:
    # - candidates>1: treat each candidate as a single attempt number (attempt0+idx)
    # - candidates==1: allow retries across attempts (attempt0+1..attempt0+max_retries)
    max_retries = int(getattr(STATE.agent_policy, "max_retries", 5) or 5)
    max_retries = max(1, min(max_retries, 20))

    def _run_one(*, idx: int, attempt: int, effective: str, strategy: str) -> dict[str, Any]:
        code = STATE.codegen.generate_code(effective, error=None, previous_code=None)
        code = _ensure_main_called(code)

        warnings = scan_fn(code)
        needs_full = classify_warnings(warnings)

        # Normalize idx to 0-based internally; stored candidate is always 1-based.
        cand = int(idx) + 1

        if needs_full.get("policy_block"):
            row = {
                "run_id": run_id,
                "created_ts": _now(),
                "status": STATUS_BLOCKED,
                "attempt": attempt,
                "cwd": saved_cwd,
                "prompt": base_prompt,
                "code": code,
                "warnings": json.dumps(warnings),
                "approvals": json.dumps({}),
                "stdout": "",
                "stderr": "",
                "error": "POLICY_VIOLATION",
                "candidate": cand,
                "candidate_attempt": 1,
                "candidate_score": 0,
                "outcome_reason": json.dumps({"primary": "policy_violation", "strategy": strategy}, ensure_ascii=False),
            }
            _validate_row_invariants(row)
            _persist_attempt_only(conn, row)
            return row

        needs = _approvable_needs(needs_full)
        caps = _needs_to_caps(needs)
        now_iso = _utc_now_iso()
        granted = {cap: _has_grant_for_cap(conn, cap, now_iso) for cap in caps}
        missing = [cap for cap in caps if not granted.get(cap, False)]

        if any(missing):
            row = {
                "run_id": run_id,
                "created_ts": _now(),
                "status": STATUS_NEEDS,
                "attempt": attempt,
                "cwd": saved_cwd,
                "prompt": base_prompt,
                "code": code,
                "warnings": json.dumps(warnings),
                "approvals": json.dumps({}),
                "stdout": "",
                "stderr": "",
                "error": "Pending approval required",
                "candidate": cand,
                "candidate_attempt": 1,
                "candidate_score": 0,
                "outcome_reason": json.dumps({"primary": "missing_capability", "missing_capabilities": missing, "strategy": strategy}, ensure_ascii=False),
            }
            _validate_row_invariants(row)
            _persist_attempt_only(conn, row)
            return row

        approvals = _approvals_from_needs(needs)
        if not policy_allows(STATE.agent_policy, _approvals_from_needs(needs)):
            row = {
                "run_id": run_id,
                "created_ts": _now(),
                "status": STATUS_NEEDS,
                "attempt": attempt,
                "cwd": saved_cwd,
                "prompt": base_prompt,
                "code": code,
                "warnings": json.dumps(warnings),
                "approvals": json.dumps(approvals),
                "stdout": "",
                "stderr": "",
                "error": "Core policy denies requested capabilities",
                "candidate": cand,
                "candidate_attempt": 1,
                "candidate_score": 0,
                "outcome_reason": json.dumps({"primary": "core_policy_denied", "strategy": strategy}, ensure_ascii=False),
            }
            _validate_row_invariants(row)
            _persist_attempt_only(conn, row)
            return row

        allow_imports = _allow_imports_from_approvals(approvals)

        row = {
            "run_id": run_id,
            "created_ts": _now(),
            "status": STATUS_RUNNING,
            "attempt": attempt,
            "cwd": saved_cwd,
            "prompt": base_prompt,
            "code": code,
            "warnings": json.dumps(warnings),
            "approvals": json.dumps(approvals),
            "stdout": "",
            "stderr": "",
            "error": "",
            "candidate": cand,
            "candidate_attempt": 1,
            "candidate_score": 0,
            "outcome_reason": "{}",
        }
        _validate_row_invariants(row)
        # Do not persist a RUNNING snapshot for attempts: agent_attempts is keyed by
        # (run_id, attempt) and we want one stable final row per attempt.

        stdout, stderr, err = execute_python(
            STATE.agent_policy,
            run_id,
            code,
            allow_imports=allow_imports,
            cwd=saved_cwd or None,
        )

        if err == "POLICY_VIOLATION":
            row["status"] = STATUS_BLOCKED
            row["stdout"] = stdout
            row["stderr"] = stderr
            row["error"] = "POLICY_VIOLATION"
        elif _no_stdout(stdout) and not err:
            row["status"] = STATUS_FAILED
            row["stdout"] = stdout
            row["stderr"] = stderr
            row["error"] = "EMPTY_OUTPUT: code ran but produced no output"
        elif (not err) and (stderr and stderr.strip()):
            row["status"] = STATUS_FAILED
            row["stdout"] = stdout
            row["stderr"] = stderr
            row["error"] = f"STDERR_OUTPUT: {stderr.strip()}"
        elif err:
            row["status"] = STATUS_FAILED
            row["stdout"] = stdout
            row["stderr"] = stderr
            row["error"] = (err or "").strip() or "UNKNOWN_ERROR"
        else:
            row["status"] = STATUS_SUCCESS
            row["stdout"] = stdout
            row["stderr"] = stderr
            row["error"] = ""

        row["candidate_score"] = _score_candidate(row, warnings)
        row["outcome_reason"] = json.dumps(_outcome_reason(row, warnings), ensure_ascii=False)
        _validate_row_invariants(row)
        _persist_attempt_only(conn, row)
        return row


    if candidates_n == 1:
        # Single-candidate with retries across attempts
        plan = plans[0]
        effective = str(plan.get("effective_prompt") or base_prompt)
        strategy = str(plan.get("strategy") or "")
        last_row: Optional[dict[str, Any]] = None

        for i in range(1, max_retries + 1):
            attempt = attempt0 + i
            last_row = _run_one(idx=0, attempt=attempt, effective=effective, strategy=strategy)
            all_rows.append(last_row)
            st = (last_row.get("status") or "").strip()
            if st == STATUS_SUCCESS:
                break
            if st in {STATUS_NEEDS, STATUS_BLOCKED}:
                break

    else:
        # Multi-candidate: 1 attempt per candidate.
        # IMPORTANT: agent_attempts is keyed by (run_id, attempt), so each candidate
        # must use a unique attempt number to avoid overwriting prior candidates.
        for i, plan in enumerate(plans):
            # Global monotonically increasing attempt numbers across the whole run.
            attempt = attempt0 + (i + 1)
            effective = str(plan.get("effective_prompt") or base_prompt)
            strategy = str(plan.get("strategy") or "")
            row = _run_one(idx=i, attempt=attempt, effective=effective, strategy=strategy)
            all_rows.append(row)

    winner = get_winner_attempt(conn, run_id)
    if winner:
        try:
            _finalize_run(run_id, winner_row=winner, all_rows=all_rows)
        except Exception:
            pass

        # Ensure agent_runs reflects the winner snapshot, while leaving agent_attempts
        # history intact (multi-candidate attempts are keyed by (run_id, attempt)).
        try:
            ensure_db_schema(conn)
            snap = _run_snapshot_from_attempt(winner)
            _save_run(conn, snap)
            conn.commit()
        except Exception:
            pass

    latest = get_run(conn, run_id) or {}
    return {
        "status": (latest.get("status") or "").strip(),
        "stdout": latest.get("stdout") or "",
        "stderr": latest.get("stderr") or "",
        "error": latest.get("error") or "",
    }


def _ensure_monitor():
    if STATE.monitor is None:
        s = STATE.settings
        mon_conn = connect(STATE.db_path)
        STATE.monitor = MonitorService(mon_conn, s.poll_interval_sec, min_block_sec=s.min_block_sec)


def _require_memory_admin(x_admin_token: Optional[str]) -> None:
    expected = (getattr(STATE.settings, "memory_admin_token", "") or "").strip()
    provided = (x_admin_token or "").strip()

    if not expected:
        raise HTTPException(status_code=503, detail="MEMORY_ADMIN_TOKEN not configured")

    if (not provided) or (not secrets.compare_digest(provided, expected)):
        raise HTTPException(status_code=403, detail="Forbidden")


def _require_admin(request: Request) -> None:
    expected = (os.getenv("SPARK_ADMIN_TOKEN") or os.getenv("ADMIN_TOKEN") or "").strip()
    if not expected and STATE.settings is not None:
        expected = (getattr(STATE.settings, "spark_admin_token", "") or "").strip()

    if not expected:
        return

    header_name = os.getenv("SPARK_ADMIN_HEADER", "X-Admin-Token")
    got = (
        (request.headers.get("X-Admin-Token") or "").strip()
        or (request.headers.get("X-Spark-Admin-Token") or "").strip()
        or (request.headers.get(header_name) or "").strip()
    )

    if not got:
        raise HTTPException(status_code=401, detail="unauthorized")

    if not secrets.compare_digest(got, expected):
        raise HTTPException(status_code=403, detail="forbidden")


def _capabilities_open_mode() -> bool:
    v = (os.getenv("SPARK_CAPABILITIES_REQUIRE_ADMIN") or "").strip().lower()
    return v not in {"1", "true", "yes", "on"}


def _score_candidate(row: dict[str, Any], warnings: list[str]) -> int:
    status = (row.get("status") or "").strip()
    stdout = (row.get("stdout") or "")
    stderr = (row.get("stderr") or "")
    err = (row.get("error") or "")

    score = 0

    if status == STATUS_SUCCESS:
        score += 1000
    elif status == STATUS_NEEDS:
        score -= 200
    elif status == STATUS_FAILED:
        score -= 500
    elif status == STATUS_BLOCKED:
        score -= 1000
    else:
        score -= 600

    score -= (len(warnings or []) * 20)

    if stderr and stderr.strip():
        score -= 200

    out = stdout.strip()

    if status == STATUS_SUCCESS and not out:
        score -= 800

    if out:
        score += 50

    lines = [ln for ln in stdout.splitlines() if ln.strip()]
    if len(lines) == 1:
        score += 40
    elif len(lines) > 1:
        score -= 40 * (len(lines) - 1)

    if out:
        score -= min(len(out), 400) // 4

    prompt = (row.get("prompt") or "").strip().lower()
    out_l = out.lower()
    if prompt and prompt[:30] in out_l:
        score -= 300
    if "user prompt" in out_l or "strategy:" in out_l or "spark_candidate_strategy" in out_l:
        score -= 300

    if err and status != STATUS_SUCCESS:
        score -= 50

    return int(score)


def _rank_attempt_rows(attempts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    ordered = sorted(
        attempts,
        key=lambda r: (
            -int(r.get("candidate_score", 0)),
            int(r.get("attempt", 0)),
            int(r.get("candidate", 1)),
            int(r.get("candidate_attempt", 1)),
        ),
    )

    out: list[dict[str, Any]] = []
    rank = 1
    for r in ordered:
        rr = dict(r)
        rr["rank_position"] = rank
        out.append(rr)
        rank += 1
    return out


def _update_attempt_rank(
    conn,
    *,
    run_id: str,
    attempt: int,
    candidate: int = 1,
    candidate_attempt: int = 1,
    rank_position: int,
) -> None:
    ensure_db_schema(conn)
    conn.execute(
        """UPDATE agent_attempts
           SET rank_position=? WHERE run_id=? AND attempt=? AND candidate=? AND candidate_attempt=?""",
        (int(rank_position), run_id, int(attempt), int(candidate), int(candidate_attempt)),
    )


def _outcome_reason(row: dict[str, Any], warnings: list[str]) -> dict[str, Any]:
    status = row.get("status")

    if status == STATUS_SUCCESS:
        if row.get("stderr"):
            return {"kind": "failed", "primary": "stderr_output", "details": ["Program wrote to stderr"]}
        if _no_stdout(row.get("stdout", "")):
            return {"kind": "failed", "primary": "empty_output", "details": ["Program produced no visible output"]}
        return {"kind": "success", "primary": "clean_stdout", "details": ["Produced stdout without stderr"]}

    if status == STATUS_NEEDS:
        return {
            "kind": "needs_approval",
            "primary": "missing_capability",
            "details": _needs_to_caps(classify_warnings(warnings)),
        }

    if status == STATUS_BLOCKED:
        return {"kind": "blocked", "primary": "policy_violation", "details": warnings or []}

    return {"kind": "failed", "primary": "execution_error", "details": [row.get("error") or "unknown"]}


def _validate_row_invariants(row: dict[str, Any]) -> None:
    status = (row.get("status") or "").strip()
    attempt = int(row.get("attempt") or 0)

    if not row.get("run_id"):
        raise RuntimeError("Invariant failed: run_id missing")
    if attempt < 1 and status in {STATUS_RUNNING, STATUS_SUCCESS, STATUS_FAILED, STATUS_NEEDS, STATUS_BLOCKED}:
        raise RuntimeError(f"Invariant failed: attempt must be >= 1 for status={status}")

    if status == STATUS_NEEDS:
        if (row.get("stdout") or "").strip():
            raise RuntimeError("Invariant failed: needs_approval must not have stdout")
        if (row.get("stderr") or "").strip():
            raise RuntimeError("Invariant failed: needs_approval must not have stderr")


def _mem_project() -> str:
    s = getattr(STATE, "settings", None)
    p = getattr(s, "mem_project", None) if s is not None else None
    return (p or "spark").strip() or "spark"


def _strip_success_prefix_for_display(text: str) -> str:
    t = (text or "")
    if t.startswith("SUCCESS_PATTERN:"):
        return t[len("SUCCESS_PATTERN:") :].lstrip()
    return t


def _normalize_memory(*, run_id: str, text: str, metadata: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    """Enforce a minimal schema contract for all stored memories.

    Required fields:
      - project, type, run_id, status, tags, version, created_ts
    Defaults:
      - active=True
      - dedupe_key=sha256(type|project|normalized_text)[:24]
      - deterministic tag: dedupe:<dedupe_key>
    """
    md_in = dict(metadata or {})

    # Allowlist known schema keys.
    core_keys = {
        "project",
        "type",
        "run_id",
        "status",
        "tags",
        "version",
        "created_ts",
        "active",
        "dedupe_key",
    }

    # Additional non-core keys that are allowed at top-level because
    # dedupe/filters/readers depend on them.
    passthrough_keys = {
        "prompt",
        "cwd",
        "warnings",
        "candidate",
        "candidate_score",
        "missing_capabilities",
        "error_kind",
        "failure_sig",
        "text_hash",
    }

    known_keys = core_keys | passthrough_keys
    extra: dict[str, Any] = {}
    for k, v in list(md_in.items()):
        if k not in known_keys:
            extra[k] = v

    proj = (md_in.get("project") or "").strip() or _mem_project()
    mem_type = (md_in.get("type") or "").strip().lower() or "rule"
    if mem_type not in {"rule", "success", "failure"}:
        raise ValueError(f"invalid memory type: {mem_type}")

    status = (md_in.get("status") or "").strip()

    tags_raw = md_in.get("tags")
    if tags_raw is None:
        tags_list: list[str] = []
    elif isinstance(tags_raw, list):
        tags_list = [str(t).strip() for t in tags_raw if str(t).strip()]
    else:
        raise ValueError("tags must be a list")

    try:
        version = int(md_in.get("version") or 1)
    except Exception:
        raise ValueError("version must be an int")

    created_ts = (md_in.get("created_ts") or "").strip()
    if not created_ts:
        created_ts = datetime.now(timezone.utc).isoformat(timespec="seconds")

    active = md_in.get("active")
    if active is None:
        active_bool = True
    elif isinstance(active, bool):
        active_bool = active
    else:
        raise ValueError("active must be a bool")

    norm_text = " ".join((text or "").strip().split())
    if not norm_text:
        norm_text = (text or "").strip()
    if not norm_text:
        raise ValueError("text must be non-empty")

    dk = (md_in.get("dedupe_key") or "").strip()
    if not dk:
        raw = f"{mem_type}|{proj}|{norm_text}"
        dk = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]

    dtag = f"dedupe:{dk}"
    if dtag not in tags_list:
        tags_list.append(dtag)

    md: dict[str, Any] = {
        "project": proj,
        "type": mem_type,
        "run_id": (run_id or md_in.get("run_id") or "").strip(),
        "status": status,
        "tags": tags_list,
        "version": version,
        "created_ts": created_ts,
        "active": active_bool,
        "dedupe_key": dk,
    }
    for k in passthrough_keys:
        if k in md_in:
            md[k] = md_in.get(k)
    if extra:
        md["extra"] = extra

    # Required keys must exist (even if empty strings are allowed for status).
    for k in ("project", "type", "run_id", "status", "tags", "version", "created_ts"):
        if k not in md:
            raise ValueError(f"missing required memory field: {k}")

    return (text or "").strip(), md


def _memory_degraded() -> bool:
    return (getattr(STATE, "memory_backend", "") or "") == "mem0" and (not bool(getattr(STATE, "memory_ok", True)))


def _memory_quality_gate(text: str, md: dict[str, Any]) -> tuple[bool, str]:
    """
    Basic quality gate for memories.
    Returns (ok, reason). If not ok, caller should skip storing.
    """
    t = " ".join((text or "").strip().split())
    if not t:
        return False, "empty_text"

    mem_type = str(md.get("type") or "").strip().lower()
    tags = md.get("tags") if isinstance(md.get("tags"), list) else []

    # Never store healthcheck probes permanently from normal paths.
    # The dedicated /memory/health endpoint manages its own writes.
    if "healthcheck" in [str(x).lower() for x in tags]:
        return False, "healthcheck_tag"

    # Generic junk filters
    low = t.lower()
    if low in {"ok", "okay", "done", "success", "true", "false"}:
        return False, "trivial_token"

    if t.isdigit() and len(t) <= 10:
        return False, "trivial_number"

    # Type-specific rules
    if mem_type == "success":
        # success should be reusable, not a raw stdout dump
        if len(t) < 3:
            return False, "success_too_short"
        if "IMPORTANT_SIGNAL" in t or "IMPORTANT_FAILURE" in t:
            return False, "success_contains_failure_marker"

    if mem_type == "failure":
        # failures should be concise and signal-y
        if len(t) < 15:
            return False, "failure_too_short"
        # avoid storing huge tracebacks
        if len(t) > 1200:
            return False, "failure_too_long"

    if mem_type == "rule":
        # rules should be short constraints
        if len(t) > 800:
            return False, "rule_too_long"

    return True, "ok"


# ---- Memory degradation rate limit ----
_MEM_DEGRADED_LAST_LOG_TS = 0.0


def _memory_log_degraded_once(reason: str) -> None:
    import time

    global _MEM_DEGRADED_LAST_LOG_TS
    now = time.time()
    # log at most once per 60 seconds
    if now - _MEM_DEGRADED_LAST_LOG_TS < 60:
        return
    _MEM_DEGRADED_LAST_LOG_TS = now
    log_jsonl(
        "logs/audit.jsonl",
        {"type": "memory.degraded", "backend": getattr(STATE, "memory_backend", "") or "", "reason": reason},
    )


def _memory_mark_error(*, op: str, error: Exception, run_id: str = "", metadata: Optional[dict[str, Any]] = None) -> None:
    backend = getattr(STATE, "memory_backend", "") or ""
    msg = str(error) or error.__class__.__name__
    if backend == "mem0":
        STATE.memory_ok = False
        STATE.memory_error = msg
        _memory_log_degraded_once(f"{op}: {msg}")
    log_jsonl(
        "logs/audit.jsonl",
        {
            "type": "memory.error",
            "op": op,
            "backend": backend,
            "error": msg,
            "run_id": (run_id or "").strip(),
            "metadata": metadata or {},
        },
    )


def _memory_index_upsert(mid: str, md: dict[str, Any]) -> None:
    if not mid:
        return

    try:
        proj = str(md.get("project") or _mem_project())
        mem_type = str(md.get("type") or "rule")
        run_id = str(md.get("run_id") or "")
        created_ts = str(md.get("created_ts") or datetime.now(timezone.utc).isoformat(timespec="seconds"))
        tags = md.get("tags") if isinstance(md.get("tags"), list) else []
        meta_json = json.dumps(md or {})
        text = str(md.get("_text", "") or "")
        active = 1
        try:
            v = md.get("active")
            if v is None:
                active = 1
            elif isinstance(v, bool):
                active = 1 if v else 0
            elif isinstance(v, (int, float)):
                active = 1 if int(v) != 0 else 0
            elif isinstance(v, str):
                active = 0 if v.strip().lower() in {"0", "false", "no", "off"} else 1
            else:
                active = 1
        except Exception:
            active = 1
        dedupe_key = str(md.get("dedupe_key") or "")
        backend = getattr(STATE, "memory_backend", "") or ""

        with db() as conn:
            ensure_db_schema(conn)
            conn.execute(
                """
                INSERT INTO memory_index (id, backend, project, type, run_id, tags_json, created_ts, metadata_json, text, active, dedupe_key)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                  backend=excluded.backend,
                  project=excluded.project,
                  type=excluded.type,
                  run_id=excluded.run_id,
                  tags_json=excluded.tags_json,
                  created_ts=excluded.created_ts,
                  metadata_json=excluded.metadata_json,
                  text=excluded.text,
                  active=excluded.active,
                  dedupe_key=excluded.dedupe_key
                """,
                (mid, backend, proj, mem_type, run_id, json.dumps(tags), created_ts, meta_json, text, int(active), dedupe_key),
            )
            conn.commit()
    except Exception:
        return


def _memory_index_get(mid: str) -> Optional[dict[str, Any]]:
    try:
        if not mid:
            return None
        with db() as conn:
            ensure_db_schema(conn)
            row = conn.execute(
                """
                SELECT id, backend, project, type, run_id, tags_json, created_ts, metadata_json, text, active, dedupe_key
                FROM memory_index
                WHERE id = ?
                LIMIT 1
                """,
                (mid,),
            ).fetchone()
        if not row:
            return None
        return {
            "id": row[0],
            "backend": row[1],
            "project": row[2],
            "type": row[3],
            "run_id": row[4],
            "tags": json.loads(row[5] or "[]"),
            "created_ts": row[6],
            "metadata": json.loads(row[7] or "{}"),
            "text": row[8] or "",
            "active": bool(int(row[9] or 0)),
            "dedupe_key": row[10] or "",
        }
    except Exception:
        return None


def _memory_index_delete(*, ids: Optional[list[str]] = None, filters: Optional[dict[str, Any]] = None) -> int:
    ids = [i.strip() for i in (ids or []) if isinstance(i, str) and i.strip()]
    filters = filters or {}

    clauses: list[str] = []
    params: list[Any] = []

    if ids:
        placeholders = ",".join(["?"] * len(ids))
        clauses.append(f"id IN ({placeholders})")
        params.extend(ids)

    for key, col in (
        ("project", "project"),
        ("type", "type"),
        ("run_id", "run_id"),
        ("backend", "backend"),
        ("dedupe_key", "dedupe_key"),
    ):
        v = filters.get(key)
        if isinstance(v, str) and v.strip():
            clauses.append(f"{col} = ?")
            params.append(v.strip())

    if "active" in filters and filters.get("active") is not None:
        av = filters.get("active")
        if isinstance(av, bool):
            clauses.append("active = ?")
            params.append(1 if av else 0)
        elif isinstance(av, (int, float)):
            clauses.append("active = ?")
            params.append(1 if int(av) != 0 else 0)
        elif isinstance(av, str) and av.strip():
            clauses.append("active = ?")
            params.append(0 if av.strip().lower() in {"0", "false", "no", "off"} else 1)

    tag = filters.get("tag")
    if isinstance(tag, str) and tag.strip():
        # good-enough tag filtering against JSON string
        clauses.append("tags_json LIKE ?")
        params.append(f"%\"{tag.strip()}\"%")

    if not clauses:
        return 0

    where = " AND ".join(clauses)
    try:
        with db() as conn:
            ensure_db_schema(conn)
            cur = conn.execute(f"DELETE FROM memory_index WHERE {where}", params)
            conn.commit()
            return int(cur.rowcount or 0)
    except Exception:
        return 0


def _memory_recall_context(
    prompt: str,
    *,
    mem_type: str = "",
    top_k: int = 8,
    max_chars: int = 1200,
) -> str:
    svc = STATE.memory
    if svc is None:
        return ""

    if _memory_degraded():
        return ""

    max_chars = max(200, int(max_chars or 1200))

    def _safe_type(t: Any) -> str:
        return (t or "").strip().lower()

    def _as_record(it) -> tuple[str, dict[str, Any]]:
        if hasattr(it, "text"):
            txt = (getattr(it, "text", "") or "").strip()
            md = getattr(it, "metadata", {}) or {}
        else:
            txt = ((it or {}).get("text") or "").strip()
            md = (it or {}).get("metadata") or {}
        if not isinstance(md, dict):
            md = {}
        if (md.get("type") or "") == "success":
            txt = _strip_success_prefix_for_display(txt)
        return txt, md

    def _is_active(md: dict[str, Any]) -> bool:
        v = md.get("active")
        if v is None:
            return True
        if isinstance(v, bool):
            return v
        if isinstance(v, str):
            return v.strip().lower() not in {"0", "false", "no", "off"}
        return True

    def _append_lines(buf: list[str], lines: list[str], remaining: int) -> int:
        for line in lines:
            if remaining <= 0:
                break
            need = len(line) + 1
            if need <= remaining:
                buf.append(line)
                remaining -= need
            else:
                if remaining > 10:
                    truncated = line[: max(0, remaining - 2)] + "…"
                    buf.append(truncated)
                    remaining = 0
                break
        return remaining

    try:
        proj = _mem_project()
        priority = ["rule", "failure", "success"]

        is_mem0 = (getattr(STATE, "memory_backend", "") or "").strip().lower() == "mem0"

        # Per-section caps (prompt bloat control)
        section_caps: dict[str, int] = {"rule": 5, "failure": 5, "success": 2}

        wanted: list[str]
        if mem_type:
            mt = _safe_type(mem_type)
            wanted = [mt] if mt else priority
        else:
            wanted = priority

        # Always keep all buckets so section ordering is stable.
        recalled: dict[str, list[Any]] = {t: [] for t in priority}

        def _sort_records(items: list[Any], *, cap: Optional[int] = None) -> list[Any]:
            def _ts(it) -> str:
                if hasattr(it, "created_ts"):
                    return getattr(it, "created_ts") or ""
                md = getattr(it, "metadata", {}) if hasattr(it, "metadata") else {}
                if not isinstance(md, dict):
                    md = {}
                return str(md.get("created_ts") or "")

            out = sorted(items, key=_ts, reverse=True)
            return out[:cap] if cap else out

        for t in wanted:
            filters = {"project": proj, "type": t}
            try:
                recalled[t] = svc.recall(prompt or "", top_k=top_k, filters=filters) or []
                if (not is_mem0) and (not recalled[t]):
                    # For local backends we can safely enrich context by fetching recent items.
                    recalled[t] = svc.recall("", top_k=top_k, filters=filters) or []
            except Exception as e:
                _memory_mark_error(
                    op="recall",
                    error=e,
                    run_id="",
                    metadata={"filters": filters, "query": (prompt or "")[:80]},
                )
                return ""

        # For local backends, if the caller didn't restrict to a single type,
        # populate all sections with recent items (tests expect stable sections).
        if (not is_mem0) and (not mem_type):
            any_hits = any(recalled[t] for t in priority)
            if not any_hits:
                for t in priority:
                    filters = {"project": proj, "type": t}
                    try:
                        recalled[t] = svc.recall("", top_k=top_k, filters=filters) or []
                    except Exception:
                        recalled[t] = []

        any_hits = any(recalled[t] for t in wanted)

        if not any_hits:
            # If prompt yields nothing but there are global rules, show them.
            # For mem0, keep this to a single extra call (avoid per-type fallbacks).
            try:
                recalled["rule"] = svc.recall("", top_k=top_k, filters={"project": proj, "type": "rule"}) or []
                wanted = ["rule"]
            except Exception as e:
                _memory_mark_error(
                    op="recall",
                    error=e,
                    run_id="",
                    metadata={"filters": {"project": proj, "type": "rule"}, "query": ""},
                )
                return ""

        out_lines: list[str] = []
        remaining = max_chars

        header = "PROJECT MEMORY (use as constraints/patterns only if relevant):"
        remaining = _append_lines(out_lines, [header], remaining)

        seen_texts: set[str] = set()
        any_bullets = False

        section_titles = {"rule": "[RULES]", "failure": "[FAILURES]", "success": "[SUCCESSES]"}

        # Render sections in stable priority order.
        render_order = [t for t in priority if (t in wanted)]

        for t in render_order:
            items = recalled.get(t) or []

            sec = section_titles.get(t, f"[{t.upper()}]")
            remaining = _append_lines(out_lines, [sec], remaining)
            if remaining <= 0:
                break

            if items:
                items = _sort_records(items, cap=section_caps.get(t))

            lines: list[str] = []
            for it in items:
                txt, _md = _as_record(it)
                if not _is_active(_md):
                    continue
                if not txt:
                    continue
                if txt in seen_texts:
                    continue
                seen_texts.add(txt)
                lines.append(f"- {txt}")
                any_bullets = True

            # IMPORTANT: keep section headers even if there are no displayable
            # lines (e.g., query mismatch but the type exists). Tests expect
            # the sections to appear in priority order.
            remaining = _append_lines(out_lines, lines, remaining)
            if remaining <= 0:
                break

        if (len(out_lines) == 1) or (not any_bullets):
            return ""

        return "\n".join(out_lines).rstrip() + "\n"
    except Exception:
        return ""


def _memory_recall_context_with_telemetry(
    prompt: str,
    *,
    top_k: int = 8,
    max_chars: int = 1200,
) -> tuple[str, dict[str, Any]]:
    """
    Wrapper that returns both the memory context string and lightweight
    telemetry about how it was constructed, without logging any memory
    contents.
    """
    ctx = _memory_recall_context(prompt, top_k=top_k, max_chars=max_chars)

    tel: dict[str, Any] = {
        "backend": getattr(STATE, "memory_backend", "") or "unknown",
        "degraded": bool(_memory_degraded()),
        "prompt_len": len((prompt or "").strip()),
        "ctx_chars": len(ctx or ""),
        "rules": 0,
        "failures": 0,
        "successes": 0,
    }

    # Parse section counts from ctx without storing content
    if ctx:
        lines = [ln.strip() for ln in ctx.splitlines()]
        section = ""
        for ln in lines:
            if ln == "[RULES]":
                section = "rules"
            elif ln == "[FAILURES]":
                section = "failures"
            elif ln == "[SUCCESSES]":
                section = "successes"
            elif ln.startswith("- ") and section in {"rules", "failures", "successes"}:
                tel[section] += 1

    return ctx, tel


def _memory_remember(*, run_id: str, text: str, metadata: dict[str, Any], source: str = "") -> Optional[str]:
    svc = STATE.memory
    if svc is None:
        return None

    if _memory_degraded():
        return None

    try:
        norm_text, norm_md = _normalize_memory(run_id=run_id, text=text, metadata=metadata)
        if not norm_text:
            return None

        ok_q, why_q = _memory_quality_gate(norm_text, norm_md)
        if not ok_q:
            log_jsonl(
                "logs/audit.jsonl",
                {
                    "type": "memory.skip",
                    "why": why_q,
                    "mem_type": norm_md.get("type"),
                    "project": norm_md.get("project"),
                    "run_id": (run_id or "").strip(),
                    "backend": getattr(STATE, "memory_backend", "") or "unknown",
                },
            )
            return None

        # Dedupe is handled by the configured MemoryService wrapper (e.g.
        # DedupeMemoryService). Avoid an extra pre-check recall here.
        mid = svc.remember(run_id=run_id, text=norm_text, metadata=norm_md)

        # Store text alongside metadata in the index for operator workflows.
        md_for_index = dict(norm_md)
        md_for_index["_text"] = norm_text
        _memory_index_upsert(mid, md_for_index)
        log_jsonl(
            "logs/audit.jsonl",
            {
                "type": "memory.write",
                "id": mid,
                "run_id": (run_id or "").strip(),
                "mem_type": norm_md.get("type"),
                "tags": norm_md.get("tags") or [],
                "project": norm_md.get("project"),
                "source": (source or "").strip() or "unknown",
                "deduped": False,
                "backend": getattr(STATE, "memory_backend", "") or "unknown",
            },
        )
        return mid
    except Exception as e:
        _memory_mark_error(op="remember", error=e, run_id=run_id, metadata=metadata)
        return None


def _auto_learn_from_run(run_id: str, winner_row: dict[str, Any]) -> None:
    _ensure_state_initialized()

    svc = STATE.memory
    if svc is None:
        return

    # If memory is degraded (e.g. mem0 backend failed), skip auto-learn
    # writes entirely. The degradation is already logged elsewhere.
    if _memory_degraded():
        return

    settings = STATE.settings
    auto_learn_enabled = bool(getattr(settings, "auto_learn", False))
    if not auto_learn_enabled:
        return

    try:
        min_score = int(getattr(settings, "auto_learn_min_score", 0) or 0)
    except Exception:
        min_score = 0

    try:
        max_text_chars = int(getattr(settings, "auto_learn_max_text_chars", 800) or 800)
    except Exception:
        max_text_chars = 800
    max_text_chars = max(100, max_text_chars)

    try:
        with db() as conn:
            attempts = get_attempts(conn, run_id)
    except Exception:
        return

    if not attempts:
        return

    win = dict(winner_row or {}) if winner_row else None
    if not win:
        try:
            with db() as conn:
                ranked = get_ranked_attempts(conn, run_id)
            win = ranked[0] if ranked else None
        except Exception:
            win = None

    def _is_same_attempt(a: dict[str, Any], b: dict[str, Any]) -> bool:
        if not a or not b:
            return False
        return (
            (a.get("attempt") == b.get("attempt"))
            and (a.get("candidate") == b.get("candidate"))
            and (a.get("candidate_attempt") == b.get("candidate_attempt"))
        )

    proj = _mem_project()

    def _is_trivial_success_stdout(text: str) -> bool:
        t = (text or "").strip()
        if not t:
            return True
        if len(t) < 3:
            return True
        if t.replace("\n", "").strip().isdigit() and len(t) <= 10:
            return True
        low = t.lower().strip()
        if low in {"ok", "okay", "done", "success", "true", "false"}:
            return True
        return False

    def _classify_failure(row: dict[str, Any]) -> tuple[bool, str]:
        status = (row.get("status") or "").strip()
        if status == STATUS_NEEDS:
            # Missing capability grants are a high-signal failure mode we want to learn from.
            return True, "MISSING_CAPABILITY_GRANT"
        err = (row.get("error") or "").strip()
        stderr = (row.get("stderr") or "").strip()
        raw = (err or "") + "\n" + stderr
        up = raw.upper()
        if "EMPTY_OUTPUT" in up:
            return True, "EMPTY_OUTPUT"
        if "STDERR_OUTPUT" in up:
            return True, "STDERR_OUTPUT"
        if "POLICY_VIOLATION" in up:
            return True, "POLICY_VIOLATION"
        if "MISSING_CAPABILITY" in up or ("MISSING" in up and "CAPABILIT" in up):
            return True, "MISSING_CAPABILITY_GRANT"
        if "EXHAUSTED_RETRIES" in up:
            return True, "EXHAUSTED_RETRIES"
        if "FAILED AFTER" in up and "ATTEMPTS" in up:
            return True, "EXHAUSTED_RETRIES"
        try:
            _reason, primary = parse_outcome_reason(row.get("outcome_reason"))
            p = (primary or "").strip().lower()
        except Exception:
            p = ""
        if p in {"empty_output", "stderr_output", "policy_violation", "missing_capability"}:
            return True, p.upper()
        if status in {STATUS_BLOCKED, STATUS_NEEDS}:
            kind = "POLICY_VIOLATION" if status == STATUS_BLOCKED else "MISSING_CAPABILITY_GRANT"
            return True, kind
        return False, ""

    # 1) Winner
    if win is not None:
        status = (win.get("status") or "").strip()
        score = int(win.get("candidate_score") or 0)

        if status == STATUS_SUCCESS and score >= min_score:
            prompt = win.get("prompt") or ""
            stdout = (win.get("stdout") or "").strip()

            # Store compact, reusable rules instead of dumping prompt/stdout.
            rules: list[str] = []
            if _no_stdout(stdout):
                rules.append("Always print a visible result to stdout.")
            if (win.get("stderr") or "").strip():
                rules.append("Avoid writing to stderr for successful runs; route user-facing output to stdout.")
            out_l = stdout.lower().strip()
            pfx = (prompt or "").strip().lower()[:30]
            if pfx and pfx in out_l:
                rules.append("Do not echo the full prompt in output; print only required results.")
            if "strategy:" in out_l or "user prompt" in out_l or "spark_candidate_strategy" in out_l:
                rules.append("Do not print internal planning/strategy text; output only final answer.")
            if len(stdout) > 400:
                rules.append("Keep stdout concise; avoid verbose logs in the final output.")

            compat_prefix = bool(getattr(STATE.settings, "compat_success_prefix", True))
            text = ("SUCCESS_PATTERN: " if compat_prefix else "") + " ".join(rules)
            text = text[:max_text_chars]

            try:
                warnings_list = json.loads(win.get("warnings") or "[]")
            except Exception:
                warnings_list = []

            meta = {
                "type": "success",
                "project": proj,
                "run_id": run_id,
                "status": STATUS_SUCCESS,
                "prompt": prompt,
                "cwd": win.get("cwd") or "",
                "warnings": warnings_list,
                "candidate": int(win.get("candidate") or 1),
                "candidate_score": score,
                "tags": ["auto_learn", "winner"],
                "version": 1,
            }
            # Enqueue for operator review; optionally strict auto-approve.
            ok_q, _why_q = _memory_quality_gate(text, meta)
            strict_ok = ok_q and (score >= (min_score + 100))
            if strict_ok:
                _memory_remember(run_id=run_id, text=text, metadata=meta, source="auto_learn_auto_approve")
                log_jsonl(
                    "logs/audit.jsonl",
                    {"type": "memory.review.approve", "queue_id": "", "memory_id": "", "run_id": run_id, "auto": True},
                )
            else:
                _review_enqueue(project=proj, mem_type="success", run_id=run_id, text=text, metadata=meta, score=score, reason="auto_learn_winner")
        else:
            important, error_kind = _classify_failure(win)
            if important and error_kind:
                # Special-case: NEEDS should store a searchable human sentence.
                if status == STATUS_NEEDS and error_kind == "MISSING_CAPABILITY_GRANT":
                    try:
                        _reason, primary = parse_outcome_reason(win.get("outcome_reason"))
                        missing_caps = _reason.get("missing_capabilities") if isinstance(_reason, dict) else None
                    except Exception:
                        missing_caps = None
                    if not isinstance(missing_caps, list):
                        missing_caps = []
                    missing_caps = [str(c).strip() for c in missing_caps if str(c).strip()]
                    missing_caps = sorted(set(missing_caps))

                    text = f"Needs approval (missing capabilities: {missing_caps})."
                    text = text[:max_text_chars]

                    meta = {
                        "type": "failure",
                        "project": proj,
                        "run_id": run_id,
                        "status": status,
                        "error_kind": "MISSING_CAPABILITY_GRANT",
                        "missing_capabilities": missing_caps,
                        "tags": ["auto_learn", "winner", "failure"],
                        "version": 1,
                    }
                    _memory_remember(run_id=run_id, text=text, metadata=meta, source="auto_learn_failure")
                    _review_enqueue(project=proj, mem_type="failure", run_id=run_id, text=text, metadata=meta, score=score, reason="auto_learn_winner")
                    # Do not fall through to IMPORTANT_SIGNAL snippet format.
                    # Non-winner failures are still handled below.
                    win = None
                else:
                    err = (win.get("error") or "").strip()
                    stderr = (win.get("stderr") or "").strip()
                    raw = (err or "") + "\n" + (stderr or "")
                    snippet = raw[:max_text_chars] if raw else ""
                    text = f"IMPORTANT_SIGNAL: kind={error_kind} snippet={snippet!r}"
                    text = text[:max_text_chars]
                    meta = {
                        "type": "failure",
                        "project": proj,
                        "run_id": run_id,
                        "status": status,
                        "error_kind": error_kind,
                        "tags": ["auto_learn", "winner", "failure"],
                        "version": 1,
                    }
                    # Back-compat: failure signals remain immediate writes (tests and
                    # downstream logic rely on recallability), but also enqueue for
                    # operator visibility.
                    _memory_remember(run_id=run_id, text=text, metadata=meta, source="auto_learn_failure")
                    _review_enqueue(project=proj, mem_type="failure", run_id=run_id, text=text, metadata=meta, score=score, reason="auto_learn_winner")

    # 2) Important non-winner failures
    for row in attempts:
        if win is not None and _is_same_attempt(row, win):
            continue

        status = (row.get("status") or "").strip()
        if status == STATUS_NEEDS:
            # Store missing-capability NEEDS once per signature (dedupe handles duplicates).
            important, error_kind = _classify_failure(row)
            if important and error_kind == "MISSING_CAPABILITY_GRANT":
                try:
                    _reason, _primary = parse_outcome_reason(row.get("outcome_reason"))
                    missing_caps = _reason.get("missing_capabilities") if isinstance(_reason, dict) else None
                except Exception:
                    missing_caps = None
                if not isinstance(missing_caps, list):
                    missing_caps = []
                missing_caps = [str(c).strip() for c in missing_caps if str(c).strip()]
                missing_caps = sorted(set(missing_caps))

                text = f"Needs approval (missing capabilities: {missing_caps})."
                text = text[:max_text_chars]
                meta = {
                    "type": "failure",
                    "project": proj,
                    "run_id": run_id,
                    "status": status,
                    "error_kind": "MISSING_CAPABILITY_GRANT",
                    "missing_capabilities": missing_caps,
                    "tags": ["auto_learn", "important_failure"],
                    "version": 1,
                }
                _memory_remember(run_id=run_id, text=text, metadata=meta, source="auto_learn_failure")
                _review_enqueue(project=proj, mem_type="failure", run_id=run_id, text=text, metadata=meta, score=int(row.get("candidate_score") or 0), reason="auto_learn_important_failure")
            continue

        important, error_kind = _classify_failure(row)
        if not important:
            continue

        prompt = row.get("prompt") or ""
        err = (row.get("error") or "").strip()
        stdout = (row.get("stdout") or "").strip()
        stderr = (row.get("stderr") or "").strip()

        pieces = [f"[{error_kind or (row.get('status') or '').strip()}] prompt={prompt!r}"]
        if err:
            pieces.append(err)
        if stderr:
            pieces.append(f"stderr={stderr}")
        if stdout and "EMPTY_OUTPUT" not in (error_kind or ""):
            pieces.append(f"stdout_snippet={stdout[:80]!r}")

        text = "IMPORTANT_SIGNAL IMPORTANT_FAILURE: " + " | ".join(pieces)
        text = text[:max_text_chars]

        try:
            warnings_list = json.loads(row.get("warnings") or "[]")
        except Exception:
            warnings_list = []

        meta = {
            "type": "failure",
            "project": proj,
            "run_id": run_id,
            "status": (row.get("status") or "").strip(),
            "prompt": prompt,
            "cwd": row.get("cwd") or "",
            "error_kind": error_kind,
            "warnings": warnings_list,
            "candidate": int(row.get("candidate") or 1),
            "candidate_score": int(row.get("candidate_score") or 0),
            "tags": ["auto_learn", "important_failure"],
            "version": 1,
        }
        # Back-compat: failure signals remain immediate writes (tests and
        # downstream logic rely on recallability), but also enqueue for review.
        _memory_remember(run_id=run_id, text=text, metadata=meta, source="auto_learn_failure")
        _review_enqueue(project=proj, mem_type="failure", run_id=run_id, text=text, metadata=meta, score=int(row.get("candidate_score") or 0), reason="auto_learn_important_failure")


# -------------------------
# Run finalization pipeline
# -------------------------
def _finalize_run(
    run_id: str,
    winner_row: dict[str, Any],
    all_rows: Optional[list[dict[str, Any]]] = None,
) -> None:
    _ensure_state_initialized()

    try:
        with db() as conn:
            ensure_db_schema(conn)
            if all_rows is None:
                all_rows = get_attempts(conn, run_id)
    except Exception:
        all_rows = all_rows or []

    if not winner_row:
        try:
            with db() as conn:
                winner_row = get_winner_attempt(conn, run_id)
        except Exception:
            winner_row = None

    if not winner_row:
        return

    try:
        ranked_attempts = _rank_attempt_rows(all_rows)
        with db() as conn:
            for ranked_row in ranked_attempts:
                _update_attempt_rank(
                    conn,
                    run_id=run_id,
                    attempt=int(ranked_row.get("attempt") or 0),
                    candidate=int(ranked_row.get("candidate") or 1),
                    candidate_attempt=int(ranked_row.get("candidate_attempt") or 1),
                    rank_position=int(ranked_row.get("rank_position", 0)),
                )
            conn.commit()
    except Exception:
        pass

    try:
        snap = _run_snapshot_from_attempt(winner_row)

        winner_candidate = int(winner_row.get("candidate") or 1)
        winner_score = int(winner_row.get("candidate_score") or 0)

        try:
            if all_rows:
                cand_ids = {int(r.get("candidate") or 1) for r in all_rows}
                candidates_total = len(cand_ids) or 1
            else:
                candidates_total = int(snap.get("candidates_total") or 1)
        except Exception:
            candidates_total = int(snap.get("candidates_total") or 1) or 1

        snap["winner_candidate"] = winner_candidate
        snap["winner_score"] = winner_score
        snap["candidates_total"] = candidates_total

        with db() as conn:
            _save_run(conn, snap)
            conn.commit()
    except Exception:
        snap = {"status": winner_row.get("status", ""), "winner_candidate": None, "winner_score": None}

    try:
        _auto_learn_from_run(run_id, winner_row=winner_row)
    except Exception:
        pass

    try:
        log_jsonl(
            "logs/audit.jsonl",
            {
                "type": "agent.run.finalize",
                "run_id": run_id,
                "status": snap.get("status"),
                "winner_candidate": snap.get("winner_candidate"),
                "winner_score": snap.get("winner_score"),
                "attempts_total": len(all_rows or []),
                "memory_backend": getattr(STATE, "memory_backend", "") or "unknown",
                "memory_degraded": bool(_memory_degraded()),
            },
        )
    except Exception:
        pass


# -------------------------
# Lifespan (replaces startup/shutdown)
# -------------------------
@asynccontextmanager
async def lifespan(app: FastAPI):
    s = load_settings()
    STATE.settings = s
    STATE.db_path = s.db_path
    ci = _ci_mode()

    has_key = bool((getattr(s, "gemini_api_key", "") or "").strip())

    if ci or (not has_key):
        STATE.ai = None
    else:
        STATE.ai = GeminiSummarizer(api_key=s.gemini_api_key, model=s.gemini_model)

    if ci or (not has_key):
        STATE.codegen = DeterministicCodegen()
        log_jsonl("logs/audit.jsonl", {"type": "codegen.backend", "backend": "deterministic", "ci": ci, "has_key": has_key})
    else:
        STATE.codegen = GeminiCodegen(api_key=s.gemini_api_key, model=s.gemini_model)
        log_jsonl("logs/audit.jsonl", {"type": "codegen.backend", "backend": "gemini", "ci": ci, "has_key": has_key})

    STATE.agent_policy = AgentPolicy(
        workspace_dir=s.workspace_dir,
        timeout_sec=30,
        max_retries=5,
        allow_network=False,
        allow_delete=False,
        allow_git=False,
        allow_shell=False,
    )

    mem_allow_fallback = (os.getenv("MEM_ALLOW_FALLBACK") or "").strip().lower() in {"1", "true", "yes", "on"}

    if s.mem_backend == "mem0":
        try:
            from .services.memory.mem0_service import Mem0MemoryService

            backend = Mem0MemoryService(
                api_key=s.mem0_api_key,
                project=s.mem_project,
                base_url=(s.mem0_base_url or "").strip() or None,
            )
            STATE.memory = DedupeMemoryService(backend)
            STATE.memory_backend = "mem0"
            STATE.memory_ok = True
            STATE.memory_error = ""
            log_jsonl("logs/audit.jsonl", {"type": "memory.backend", "backend": "mem0"})
        except Exception as e:
            if not mem_allow_fallback:
                # Fail fast by default: mem0 is first-class and must be visible when broken.
                log_jsonl(
                    "logs/audit.jsonl",
                    {
                        "type": "memory.backend_init_failed",
                        "wanted": "mem0",
                        "error": str(e),
                        "mem_allow_fallback": False,
                    },
                )
                raise

            backend = InMemoryMemoryService()
            STATE.memory = DedupeMemoryService(backend)
            STATE.memory_backend = "in_memory"
            STATE.memory_ok = False
            STATE.memory_error = str(e)
            log_jsonl(
                "logs/audit.jsonl",
                {
                    "type": "memory.backend_fallback",
                    "wanted": "mem0",
                    "fallback": "in_memory",
                    "error": str(e),
                    "mem_allow_fallback": True,
                },
            )
    else:
        backend = InMemoryMemoryService()
        STATE.memory = DedupeMemoryService(backend)
        STATE.memory_backend = "in_memory"
        STATE.memory_ok = True
        STATE.memory_error = ""
        log_jsonl("logs/audit.jsonl", {"type": "memory.backend", "backend": "in_memory"})

    with connect(STATE.db_path) as conn:
        _ensure_grants_table(conn)
        _ensure_attempts_table(conn)
        _ensure_job_queue_table(conn)
        _ensure_worker_heartbeats_table(conn)
        _ensure_memory_review_queue_table(conn)
        conn.commit()

    log_jsonl("logs/audit.jsonl", {"type": "api.start"})

    try:
        yield
    finally:
        try:
            log_jsonl("logs/audit.jsonl", {"type": "api.stop"})
        except Exception:
            pass


app = FastAPI(title="Spark Core API", version="0.2.0", lifespan=lifespan)


@app.get("/favicon.ico", include_in_schema=False)
def favicon():
    return Response(content="", media_type="image/x-icon")


@app.get("/workspace/file", include_in_schema=False)
def workspace_file(path: str = Query(..., description="Relative path under workspace/")):
    _ensure_state_initialized()
    p = _safe_workspace_path(path)
    if not p.exists() or not p.is_file():
        raise HTTPException(status_code=404, detail="not_found")

    name = p.name.lower()
    if name.endswith(".html") or name.endswith(".htm"):
        mt = "text/html"
    elif name.endswith(".js"):
        mt = "application/javascript"
    elif name.endswith(".css"):
        mt = "text/css"
    elif name.endswith(".json"):
        mt = "application/json"
    else:
        mt = "text/plain"

    try:
        content = p.read_text(encoding="utf-8", errors="ignore")
    except Exception:
        content = ""

    return Response(
        content=content,
        media_type=mt,
        headers={
            "Cache-Control": "no-store, max-age=0",
            "Pragma": "no-cache",
            "Expires": "0",
        },
    )


@app.get("/ui.js", response_class=PlainTextResponse)
def ui_js():
    return PlainTextResponse(
        content=_ui_js_source(),
        media_type="application/javascript",
        headers={
            "Cache-Control": "no-store, max-age=0",
            "Pragma": "no-cache",
            "Expires": "0",
        },
    )


@app.get("/queue/stats")
def queue_stats(request: Request):
    _require_admin(request)
    now_iso = _utc_now_iso()

    now_dt = None
    try:
        now_dt = datetime.fromisoformat(str(now_iso))
    except Exception:
        now_dt = None

    with db() as conn:
        ensure_db_schema(conn)
        _ensure_job_queue_table(conn)

        rows = conn.execute(
            """
            SELECT status, COUNT(*)
            FROM job_queue
            GROUP BY status
            """
        ).fetchall()

        counts: dict[str, int] = {str(r[0] or ""): int(r[1] or 0) for r in (rows or [])}

        # Ensure stable keys for ops consumers
        for k in ("queued", "running", "done", "failed", "canceled", "needs", "blocked"):
            counts.setdefault(k, 0)

        oldest = conn.execute(
            """
            SELECT created_ts
            FROM job_queue
            WHERE status='queued'
            ORDER BY created_ts ASC
            LIMIT 1
            """
        ).fetchone()

        oldest_age_s = None
        if oldest and (oldest[0] is not None) and str(oldest[0]).strip():
            try:
                created_dt = datetime.fromisoformat(str(oldest[0]))
                if now_dt is not None:
                    oldest_age_s = int(max(0.0, (now_dt - created_dt).total_seconds()))
            except Exception:
                oldest_age_s = None

        # stale running count (best-effort): locked_ts older than now - lease_seconds
        stale_running = None
        try:
            lease_seconds = int(os.getenv("SPARK_WORKER_LEASE_SEC", "30") or 30)
            # job_queue locked_ts is stored as sortable "%Y-%m-%d %H:%M:%S".
            cutoff = (datetime.now(timezone.utc) - timedelta(seconds=lease_seconds)).strftime("%Y-%m-%d %H:%M:%S")
            row_stale = conn.execute(
                """
                SELECT COUNT(*)
                FROM job_queue
                WHERE status='running' AND locked_ts IS NOT NULL AND locked_ts < ?
                """,
                (cutoff,),
            ).fetchone()
            stale_running = int((row_stale[0] if row_stale else 0) or 0)
        except Exception:
            stale_running = None

        return {
            "ok": True,
            "now": now_iso,
            "counts": counts,
            "oldest_queued_age_s": oldest_age_s,
            "stale_running": stale_running,
        }


@app.get("/queue/jobs")
def queue_jobs(
    request: Request,
    status: Optional[str] = None,
    locked_by: Optional[str] = None,
    older_than_seconds: Optional[int] = None,
    limit: int = 50,
    offset: int = 0,
    run_id_prefix: Optional[str] = None,
    has_error: Optional[bool] = None,
):
    _require_admin(request)

    status = (status or "").strip().lower() or None
    locked_by = (locked_by or "").strip() or None
    run_id_prefix = (run_id_prefix or "").strip() or None

    limit = max(1, min(200, int(limit or 50)))
    offset = max(0, int(offset or 0))

    now_iso = _utc_now_iso()
    now_dt = None
    try:
        now_dt = datetime.fromisoformat(str(now_iso))
    except Exception:
        now_dt = None

    cutoff_iso = None
    if older_than_seconds is not None:
        try:
            secs = int(older_than_seconds)
            if secs > 0:
                cutoff_iso = (datetime.now(timezone.utc) - timedelta(seconds=secs)).isoformat()
        except Exception:
            cutoff_iso = None

    where = []
    args: list[Any] = []

    if status:
        where.append("status = ?")
        args.append(status)
    if locked_by:
        where.append("locked_by = ?")
        args.append(locked_by)
    if run_id_prefix:
        where.append("run_id LIKE ?")
        args.append(f"{run_id_prefix}%")
    if cutoff_iso:
        where.append("created_ts != '' AND created_ts < ?")
        args.append(cutoff_iso)
    if has_error is True:
        where.append("last_error IS NOT NULL AND last_error != ''")
    elif has_error is False:
        where.append("(last_error IS NULL OR last_error = '')")

    where_sql = ("WHERE " + " AND ".join(where)) if where else ""

    with db() as conn:
        ensure_db_schema(conn)
        _ensure_job_queue_table(conn)

        rows = conn.execute(
            f"""
            SELECT run_id, status, created_ts, started_ts, finished_ts,
                   locked_by, locked_ts, cancel_requested, last_error
            FROM job_queue
            {where_sql}
            ORDER BY created_ts ASC
            LIMIT ? OFFSET ?
            """,
            tuple(args + [limit, offset]),
        ).fetchall()

        items = []
        for r in (rows or []):
            created_ts = r[2]
            locked_ts = r[6]

            age_seconds = None
            lock_age_seconds = None

            if now_dt is not None and created_ts:
                try:
                    dt = datetime.fromisoformat(str(created_ts))
                    age_seconds = int(max(0.0, (now_dt - dt).total_seconds()))
                except Exception:
                    age_seconds = None

            if now_dt is not None and locked_ts:
                try:
                    dt = datetime.fromisoformat(str(locked_ts))
                    lock_age_seconds = int(max(0.0, (now_dt - dt).total_seconds()))
                except Exception:
                    lock_age_seconds = None

            items.append(
                {
                    "run_id": r[0],
                    "status": r[1],
                    "created_ts": r[2],
                    "started_ts": r[3],
                    "finished_ts": r[4],
                    "locked_by": r[5],
                    "locked_ts": r[6],
                    "cancel_requested": int(r[7] or 0),
                    "last_error": r[8],
                    "age_seconds": age_seconds,
                    "lock_age_seconds": lock_age_seconds,
                }
            )

        return {
            "ok": True,
            "now": now_iso,
            "items": items,
            "limit": limit,
            "offset": offset,
            "filters": {
                "status": status,
                "locked_by": locked_by,
                "older_than_seconds": older_than_seconds,
                "run_id_prefix": run_id_prefix,
                "has_error": has_error,
            },
        }


@app.get("/queue/job/{run_id}")
def queue_job(request: Request, run_id: str):
    _require_admin(request)
    run_id = (run_id or "").strip()
    if not run_id:
        raise HTTPException(status_code=400, detail="run_id required")

    with db() as conn:
        ensure_db_schema(conn)
        _ensure_job_queue_table(conn)

        row = conn.execute(
            """
            SELECT job_id, run_id, status, idempotency_key, payload_json, created_ts, started_ts, finished_ts,
                   locked_by, locked_ts, cancel_requested, last_error
            FROM job_queue
            WHERE run_id = ?
            ORDER BY created_ts DESC
            LIMIT 1
            """,
            (run_id,),
        ).fetchone()

        if not row:
            raise HTTPException(status_code=404, detail="not_found")

        payload = {}
        try:
            payload = json.loads(row[4] or "{}")
            if not isinstance(payload, dict):
                payload = {}
        except Exception:
            payload = {}

        item = {
            "job_id": row[0],
            "run_id": row[1],
            "status": row[2],
            "idempotency_key": row[3],
            "payload": payload,
            "created_ts": row[5],
            "started_ts": row[6],
            "finished_ts": row[7],
            "locked_by": row[8],
            "locked_ts": row[9],
            "cancel_requested": int(row[10] or 0),
            "last_error": row[11],
        }

        return {"ok": True, "item": item}


@app.get("/queue/workers")
def queue_workers(request: Request):
    _require_admin(request)
    hb_s = int(os.getenv("WORKER_HEARTBEAT_SECONDS", "5") or 5)
    now_iso = _utc_now_iso()

    now_dt = None
    try:
        now_dt = datetime.fromisoformat(str(now_iso))
    except Exception:
        now_dt = None

    with db() as conn:
        ensure_db_schema(conn)
        _ensure_worker_heartbeats_table(conn)

        rows = conn.execute(
            """
            SELECT worker_id, last_seen_ts, pid, hostname
            FROM worker_heartbeats
            ORDER BY last_seen_ts DESC
            """
        ).fetchall()

        items = []
        for r in (rows or []):
            last_seen = str(r[1] or "")
            stale = None
            if now_dt is not None and last_seen:
                try:
                    dt = datetime.fromisoformat(last_seen)
                    stale = (now_dt - dt).total_seconds() > float(2 * hb_s)
                except Exception:
                    stale = None
            items.append(
                {
                    "worker_id": r[0],
                    "last_seen_ts": r[1],
                    "pid": r[2],
                    "hostname": r[3],
                    "stale": stale,
                }
            )

        return {"ok": True, "now": now_iso, "heartbeat_seconds": hb_s, "items": items}


@app.get("/workers")
def workers(request: Request):
    _require_admin(request)
    hb_s = int(os.getenv("WORKER_HEARTBEAT_SECONDS", "5") or 5)
    now_iso = _utc_now_iso()

    now_dt = None
    try:
        now_dt = datetime.fromisoformat(str(now_iso))
    except Exception:
        now_dt = None

    with db() as conn:
        ensure_db_schema(conn)
        _ensure_worker_heartbeats_table(conn)

        rows = conn.execute(
            """
            SELECT worker_id, last_seen_ts, pid, hostname, version, meta_json
            FROM worker_heartbeats
            ORDER BY last_seen_ts DESC
            """
        ).fetchall()

        items = []
        for r in (rows or []):
            last_seen = str(r[1] or "")
            is_stale = None
            if now_dt is not None and last_seen:
                try:
                    dt = datetime.fromisoformat(last_seen)
                    is_stale = (now_dt - dt).total_seconds() > float(2 * hb_s)
                except Exception:
                    is_stale = None
            items.append(
                {
                    "worker_id": r[0],
                    "last_seen_ts": r[1],
                    "pid": r[2],
                    "hostname": r[3],
                    "version": r[4],
                    "meta_json": r[5],
                    "is_stale": is_stale,
                }
            )

        return {"ok": True, "now": now_iso, "heartbeat_seconds": hb_s, "items": items}


@app.get("/workers/{worker_id}")
def worker_by_id(request: Request, worker_id: str):
    _require_admin(request)
    hb_s = int(os.getenv("WORKER_HEARTBEAT_SECONDS", "5") or 5)
    now_iso = _utc_now_iso()

    now_dt = None
    try:
        now_dt = datetime.fromisoformat(str(now_iso))
    except Exception:
        now_dt = None

    wid = (worker_id or "").strip()
    if not wid:
        raise HTTPException(status_code=400, detail="worker_id required")

    with db() as conn:
        ensure_db_schema(conn)
        _ensure_worker_heartbeats_table(conn)

        r = conn.execute(
            """
            SELECT worker_id, last_seen_ts, pid, hostname, version, meta_json
            FROM worker_heartbeats
            WHERE worker_id = ?
            LIMIT 1
            """,
            (wid,),
        ).fetchone()

        if not r:
            raise HTTPException(status_code=404, detail="not_found")

        last_seen = str(r[1] or "")
        is_stale = None
        if now_dt is not None and last_seen:
            try:
                dt = datetime.fromisoformat(last_seen)
                is_stale = (now_dt - dt).total_seconds() > float(2 * hb_s)
            except Exception:
                is_stale = None

        item = {
            "worker_id": r[0],
            "last_seen_ts": r[1],
            "pid": r[2],
            "hostname": r[3],
            "version": r[4],
            "meta_json": r[5],
            "is_stale": is_stale,
        }
        return {"ok": True, "now": now_iso, "heartbeat_seconds": hb_s, "item": item}


@app.get("/workers/stale")
def workers_stale(request: Request, threshold_seconds: Optional[int] = None):
    _require_admin(request)
    hb_s = int(os.getenv("WORKER_HEARTBEAT_SECONDS", "5") or 5)
    thr = int(threshold_seconds) if threshold_seconds is not None else int(2 * hb_s)
    thr = max(1, thr)

    now_iso = _utc_now_iso()
    now_dt = None
    try:
        now_dt = datetime.fromisoformat(str(now_iso))
    except Exception:
        now_dt = None

    with db() as conn:
        ensure_db_schema(conn)
        _ensure_worker_heartbeats_table(conn)

        rows = conn.execute(
            """
            SELECT worker_id, last_seen_ts, pid, hostname, version, meta_json
            FROM worker_heartbeats
            ORDER BY last_seen_ts DESC
            """
        ).fetchall()

        items = []
        for r in (rows or []):
            last_seen = str(r[1] or "")
            is_stale = False
            if now_dt is not None and last_seen:
                try:
                    dt = datetime.fromisoformat(last_seen)
                    is_stale = (now_dt - dt).total_seconds() > float(thr)
                except Exception:
                    is_stale = False
            if is_stale:
                items.append(
                    {
                        "worker_id": r[0],
                        "last_seen_ts": r[1],
                        "pid": r[2],
                        "hostname": r[3],
                        "version": r[4],
                        "meta_json": r[5],
                        "is_stale": True,
                    }
                )

        return {"ok": True, "now": now_iso, "threshold_seconds": thr, "items": items}


@app.middleware("http")
async def request_id_middleware(request: Request, call_next):
    rid = (request.headers.get("X-Request-Id") or request.headers.get("X-Request-ID") or "").strip()
    if not rid:
        rid = uuid.uuid4().hex[:12]
    request.state.request_id = rid
    resp = await call_next(request)
    resp.headers["X-Request-Id"] = rid
    return resp


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception):
    rid = getattr(getattr(request, "state", None), "request_id", None)
    # Keep details terse; stack traces stay in server logs.
    return JSONResponse(
        status_code=500,
        content={"ok": False, "error": str(exc) or "internal_error", "request_id": rid},
    )

# -------------------------
# Models
# -------------------------
class AgentRunRequest(BaseModel):
    prompt: str
    cwd: Optional[str] = None
    candidates: int = Field(1, ge=1, le=5)
    idempotency_key: Optional[str] = None

    @field_validator("cwd")
    @classmethod
    def validate_relative_cwd(cls, cwd: Optional[str]) -> Optional[str]:
        if cwd is None:
            return None

        cwd = cwd.strip()
        if not cwd:
            return None

        if cwd.startswith("/") or cwd.startswith("\\"):
            raise ValueError("cwd must be a relative path within workspace")
        if len(cwd) >= 2 and cwd[1] == ":":
            raise ValueError("cwd must be a relative path within workspace")

        parts = cwd.replace("\\", "/").split("/")
        if any(p == ".." for p in parts):
            raise ValueError("cwd may not contain '..'")
        if cwd.startswith("~"):
            raise ValueError("cwd may not start with '~'")

        return cwd.replace("\\", "/")


class GrantRequest(BaseModel):
    capability: str
    ttl_minutes: int = 30
    reason: str = ""


class MemoryRememberRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=4000)
    metadata: dict[str, Any] = Field(default_factory=dict)
    run_id: Optional[str] = None


class RevokeRequest(BaseModel):
    capability: str


class WinnerReasonResponse(BaseModel):
    run_id: str
    candidate: int
    candidate_score: int
    outcome_reason: dict[str, Any]
    outcome_reason_raw: Optional[str] = None


class AgentRunResponse(BaseModel):
    run_id: str
    status: str
    attempt: int = 0
    cwd: str = ""
    cancel_requested: bool = False
    warnings: list[str] = Field(default_factory=list)
    needs_approval: dict = Field(default_factory=dict)
    missing_capabilities: list[str] = Field(default_factory=list)
    stdout: str = ""
    stderr: str = ""
    error: str = ""
    blocked_reason: str = ""
    failed_reason: str = ""
    generated_code: str = ""  # For policy_blocked: the code that was blocked (distinct from output/history)
    artifacts: list[str] = Field(default_factory=list)  # Normalized artifact paths (from artifacts_json)

    winner_candidate: Optional[int] = None
    candidates_total: Optional[int] = None
    winner_score: Optional[int] = None

    winner_reason: dict[str, Any] = Field(default_factory=dict)
    winner_reason_primary: str = ""


class AgentRankingItem(BaseModel):
    rank_position: int
    attempt: int
    candidate: int
    candidate_attempt: int
    candidate_score: int
    status: str
    outcome_reason: dict[str, Any]


class AgentRankingResponse(BaseModel):
    run_id: str
    ranking: list[AgentRankingItem]


class AssistResponse(BaseModel):
    text: str


class ChatMessage(BaseModel):
    role: str  # "user" | "assistant"
    content: str


class ChatRequest(BaseModel):
    messages: list[ChatMessage] = Field(default_factory=list)
    message: str = ""


class ChatResponse(BaseModel):
    reply: str


class StatusResponse(BaseModel):
    monitoring: bool
    paused: bool
    db_path: str
    memory_backend: str = ""
    memory_ok: bool = True
    memory_error: str = ""
    queue_depth: int = 0
    running_jobs: int = 0
    stale_workers_count: int = 0
    oldest_queued_age_seconds: Optional[float] = None


def policy_blocked_response(
    *,
    run_id: str,
    attempt: int,
    warnings: list[str],
    cwd: str = "",
    stderr: str = "",
    stdout: str = "",
    generated_code: str = "",
    artifacts: list[str] | None = None,
    reason: str = "policy_violation",
) -> AgentRunResponse:
    arts = artifacts if artifacts is not None else []
    return AgentRunResponse(
        run_id=run_id,
        status=STATUS_BLOCKED,
        attempt=attempt,
        cwd=cwd or "",
        warnings=warnings,
        needs_approval={},
        missing_capabilities=[],
        stdout=stdout,
        stderr=stderr,
        error="POLICY_VIOLATION",
        blocked_reason="policy_violation",
        failed_reason=reason,
        generated_code=generated_code,
        artifacts=arts,
    )


# -------------------------
# Monitoring + utility endpoints
# -------------------------
@app.get("/status", response_model=StatusResponse)
def status():
    s = STATE.settings
    mon = STATE.monitor
    paused = False
    monitoring = False
    if mon is not None:
        monitoring = mon.running
        paused = getattr(mon, "_pause_event", None).is_set() if getattr(mon, "_pause_event", None) else False

    queue_depth = 0
    running_jobs = 0
    stale_workers = 0
    oldest_queued_age_s: Optional[float] = None
    try:
        hb_s = int(os.getenv("WORKER_HEARTBEAT_SECONDS", "5") or 5)
    except Exception:
        hb_s = 5

    now_iso = _utc_now_iso()
    now_dt = None
    try:
        now_dt = datetime.fromisoformat(str(now_iso))
    except Exception:
        now_dt = None

    try:
        with db() as conn:
            ensure_db_schema(conn)
            _ensure_job_queue_table(conn)
            _ensure_worker_heartbeats_table(conn)

            try:
                rowq = conn.execute("SELECT COUNT(*) FROM job_queue WHERE status='queued'").fetchone()
                queue_depth = int((rowq[0] if rowq else 0) or 0)
            except Exception:
                queue_depth = 0

            try:
                rowr = conn.execute("SELECT COUNT(*) FROM job_queue WHERE status='running'").fetchone()
                running_jobs = int((rowr[0] if rowr else 0) or 0)
            except Exception:
                running_jobs = 0

            try:
                row_oldest = conn.execute(
                    "SELECT created_ts FROM job_queue WHERE status='queued' ORDER BY created_ts ASC LIMIT 1"
                ).fetchone()
                oldest_ts = str(row_oldest[0] or "") if row_oldest else ""
                if now_dt is not None and oldest_ts:
                    try:
                        odt = datetime.fromisoformat(oldest_ts)
                        oldest_queued_age_s = max(0.0, float((now_dt - odt).total_seconds()))
                    except Exception:
                        oldest_queued_age_s = None
            except Exception:
                oldest_queued_age_s = None

            if now_dt is not None:
                try:
                    rows = conn.execute("SELECT last_seen_ts FROM worker_heartbeats").fetchall()
                    thr = float(2 * int(hb_s))
                    for (last_seen_ts,) in (rows or []):
                        last_seen = str(last_seen_ts or "")
                        if not last_seen:
                            continue
                        try:
                            dt = datetime.fromisoformat(last_seen)
                            if (now_dt - dt).total_seconds() > thr:
                                stale_workers += 1
                        except Exception:
                            continue
                except Exception:
                    stale_workers = 0
    except Exception:
        pass

    return StatusResponse(
        monitoring=monitoring,
        paused=paused,
        db_path=getattr(s, "db_path", "") if s is not None else STATE.db_path,
        memory_backend=(getattr(STATE, "memory_backend", "") or "unknown"),
        memory_ok=bool(getattr(STATE, "memory_ok", True)),
        memory_error=(getattr(STATE, "memory_error", "") or ""),
        queue_depth=queue_depth,
        running_jobs=running_jobs,
        stale_workers_count=stale_workers,
        oldest_queued_age_seconds=oldest_queued_age_s,
    )


@app.get("/observer/status")
def observer_status(request: Request):
    _require_admin(request)
    _ensure_state_initialized()
    now_iso = _utc_now_iso()
    last = None
    with db() as conn:
        ensure_context_events_table(conn)
        last = fetch_last_event(conn)

    hb_age_s = None
    try:
        if last and last.get("kind") == "heartbeat":
            hb_age_s = 0.0
        # Find most recent heartbeat regardless of last event type
        with db() as conn:
            ensure_context_events_table(conn)
            cur = conn.execute(
                """
                SELECT ts
                FROM context_events
                WHERE kind='heartbeat'
                ORDER BY seq DESC
                LIMIT 1
                """
            )
            r = cur.fetchone()
            hb_ts = str(r[0] or "") if r else ""
        if hb_ts:
            try:
                hb_dt = datetime.fromisoformat(hb_ts)
                now_dt = datetime.fromisoformat(str(now_iso))
                hb_age_s = max(0.0, float((now_dt - hb_dt).total_seconds()))
            except Exception:
                hb_age_s = None
    except Exception:
        hb_age_s = None

    enabled = (os.getenv("OBSERVER_ENABLED", "1") or "1").strip().lower() in {"1", "true", "yes", "on"}
    return {
        "now": now_iso,
        "observer_enabled": bool(enabled),
        "seconds_since_last_heartbeat": hb_age_s,
        "last_event": last,
    }


@app.get("/observer/events")
def observer_events(request: Request, last: int = Query(50)):
    _require_admin(request)
    _ensure_state_initialized()
    with db() as conn:
        ensure_context_events_table(conn)
        items = fetch_last_events(conn, limit=int(last or 50))
    return {"items": items}


@app.get("/observer/ocr/latest")
def observer_ocr_latest(request: Request):
    _require_admin(request)
    _ensure_state_initialized()
    with db() as conn:
        ensure_context_events_table(conn)
        cur = conn.execute(
            """
            SELECT seq, ts, kind, payload_json
            FROM context_events
            WHERE payload_json LIKE '%"ocr_attempted"%'
               OR payload_json LIKE '%"ocr_text"%'
               OR payload_json LIKE '%"ocr_image_path"%'
            ORDER BY seq DESC
            LIMIT 1
            """
        )
        r = cur.fetchone()
        if not r:
            return {"ok": True, "item": None}
        seq, ts, kind, payload_json = r
        payload = {}
        try:
            payload = json.loads(payload_json or "{}")
        except Exception:
            payload = {"raw": payload_json}
    return {"ok": True, "item": {"seq": int(seq or 0), "ts": str(ts or ""), "kind": str(kind or ""), "payload": payload}}


@app.get("/observer/suggestions")
def observer_suggestions(
    request: Request,
    limit: int = Query(10),
    unseen_only: int = Query(0, description="1 to return only unseen suggestions"),
):
    _require_admin(request)
    _ensure_state_initialized()
    with db() as conn:
        ensure_nudge_suggestions_table(conn)
        items = fetch_suggestions(conn, limit=int(limit or 10), unseen_only=bool(int(unseen_only or 0)))
    return {"items": items}


class SuggestionsAckRequest(BaseModel):
    ids: list[int] = Field(default_factory=list)


class SuggestionCreateRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=4000)
    trigger_kind: str = "manual"
    cooldown_key: str = "manual"


@app.post("/observer/suggestions/ack")
def observer_suggestions_ack(request: Request, req: SuggestionsAckRequest):
    _require_admin(request)
    _ensure_state_initialized()
    with db() as conn:
        ensure_nudge_suggestions_table(conn)
        n = mark_suggestions_seen(conn, ids=req.ids)
        conn.commit()
    return {"ok": True, "updated": n}


@app.post("/observer/suggestions/create")
def observer_suggestions_create(request: Request, req: SuggestionCreateRequest):
    _require_admin(request)
    _ensure_state_initialized()
    with db() as conn:
        ensure_nudge_suggestions_table(conn)
        sid = insert_nudge_suggestion(
            conn,
            NudgeSuggestion(
                ts=_utc_now_iso(),
                trigger_kind=(req.trigger_kind or "manual"),
                cooldown_key=(req.cooldown_key or "manual"),
                text=req.text,
                meta={"source": "api"},
                seen=False,
            ),
        )
        conn.commit()
    return {"ok": True, "id": sid}


# -------------------------
# Observer chat (overlay UI)
# -------------------------
def ensure_observer_chat_table(conn) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS observer_chat (
          id INTEGER PRIMARY KEY AUTOINCREMENT,
          ts TEXT NOT NULL,
          role TEXT NOT NULL,
          text TEXT NOT NULL,
          meta_json TEXT NOT NULL DEFAULT '{}'
        );
        """
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_observer_chat_ts ON observer_chat(ts);")


def _insert_observer_chat(conn, *, ts: str, role: str, text: str, meta: dict) -> int:
    ensure_observer_chat_table(conn)
    cur = conn.execute(
        """
        INSERT INTO observer_chat (ts, role, text, meta_json)
        VALUES (?, ?, ?, ?)
        """,
        (
            str(ts or _utc_now_iso()),
            str(role or ""),
            str(text or ""),
            json.dumps(meta or {}, ensure_ascii=False),
        ),
    )
    return int(cur.lastrowid or 0)


def _fetch_observer_chat(conn, *, limit: int = 50) -> list[dict[str, Any]]:
    ensure_observer_chat_table(conn)
    limit = max(1, min(int(limit or 50), 200))
    cur = conn.execute(
        """
        SELECT id, ts, role, text, meta_json
        FROM observer_chat
        ORDER BY id DESC
        LIMIT ?
        """,
        (limit,),
    )
    out: list[dict[str, Any]] = []
    for id_, ts, role, text, meta_json in (cur.fetchall() or []):
        meta = {}
        try:
            meta = json.loads(meta_json or "{}")
        except Exception:
            meta = {}
        out.append({"id": int(id_ or 0), "ts": str(ts or ""), "role": str(role or ""), "text": str(text or ""), "meta": meta})
    return out


class ObserverChatRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=4000)
    include_context: int = 1


@app.get("/observer/chat/history")
def observer_chat_history(request: Request, limit: int = Query(50)):
    _require_admin(request)
    _ensure_state_initialized()
    with db() as conn:
        items = _fetch_observer_chat(conn, limit=int(limit or 50))
    return {"items": items}


@app.post("/observer/chat")
def observer_chat(request: Request, req: ObserverChatRequest):
    _require_admin(request)
    _ensure_state_initialized()
    if STATE.ai is None:
        raise HTTPException(status_code=503, detail="AI summarizer not configured")

    now_iso = _utc_now_iso()
    msg = (req.message or "").strip()
    include_context = bool(int(req.include_context or 0))

    with db() as conn:
        ensure_context_events_table(conn)
        ensure_observer_chat_table(conn)
        _insert_observer_chat(conn, ts=now_iso, role="user", text=msg, meta={})

        evs = fetch_last_events(conn, limit=25) if include_context else []
        if include_context:
            # Best-effort: ensure the latest OCR payload is available to chat even if it's older
            # than the last N events.
            try:
                cur = conn.execute(
                    """
                    SELECT seq, ts, source, kind, severity, privacy_level, dedupe_hash, payload_json
                    FROM context_events
                    WHERE payload_json LIKE '%"ocr_text"%'
                    ORDER BY seq DESC
                    LIMIT 1
                    """
                )
                row = (cur.fetchall() or [None])[0]
                if row:
                    seq, ts, source, kind, severity, privacy_level, dedupe_hash, payload_json = row
                    payload = {}
                    try:
                        payload = json.loads(payload_json or "{}")
                    except Exception:
                        payload = {}
                    ocr_text = str((payload or {}).get("ocr_text") or "").strip()
                    if ocr_text:
                        # Avoid duplication if fetch_last_events already included this row.
                        existing_seqs = {int(e.get("seq") or 0) for e in (evs or [])}
                        if int(seq or 0) not in existing_seqs:
                            evs = list(evs or [])
                            evs.insert(
                                0,
                                {
                                    "seq": int(seq or 0),
                                    "ts": str(ts or ""),
                                    "source": str(source or ""),
                                    "kind": str(kind or ""),
                                    "severity": str(severity or "info"),
                                    "privacy_level": str(privacy_level or "safe"),
                                    "dedupe_hash": str(dedupe_hash or "") or None,
                                    "payload": payload,
                                },
                            )
            except Exception:
                pass
        # Reuse AI's event->nudge generator for now (chat-style response but concise).
        # Keep it minimal: prepend user's question into an event-like list.
        events_for_ai = list(evs or [])
        events_for_ai.insert(0, {"ts": now_iso, "kind": "user_question", "payload": {"text": msg}})
        try:
            reply = STATE.ai.nudge_from_events(events_for_ai)
        except Exception as e:
            reply = "chat_error: " + (str(e) or "unknown_error")

        _insert_observer_chat(conn, ts=_utc_now_iso(), role="assistant", text=reply, meta={"include_context": include_context})
        conn.commit()

    return {"ok": True, "ts": now_iso, "reply": reply}


@app.get("/memory/health")
def memory_health():
    _ensure_state_initialized()
    svc = STATE.memory
    if svc is None:
        return {"ok": False, "backend": "unknown", "can_read": False, "can_write": False, "project": "", "error": "memory not configured"}

    backend = getattr(STATE, "memory_backend", "") or "unknown"
    proj = _mem_project()
    err = (getattr(STATE, "memory_error", "") or "").strip() or None

    # For in-memory backend, health is purely local: if service is configured
    # and not degraded, treat it as OK.
    if backend != "mem0":
        return {
            "ok": True,
            "memory_backend": backend,
            "backend": backend,
            "can_read": True,
            "can_write": True,
            "project": proj,
            "error": err,
        }

    can_write = False
    can_read = False

    probe_token = uuid.uuid4().hex[:12]
    probe_run_id = f"health:{probe_token}"
    probe_text = f"HEALTHCHECK: token={probe_token} paths rule"
    probe_meta = {"type": "rule", "project": proj, "tags": ["healthcheck", "paths"], "version": 1}
    probe_id = ""

    # Mem0 API key sanity: ensure a key is present and (best-effort) usable.
    if backend == "mem0":
        key = (getattr(STATE.settings, "mem0_api_key", "") or "").strip()
        if not key:
            err = err or "MEM0_API_KEY missing"

    attempts = max(1, min(int(os.getenv("MEMORY_HEALTH_RETRY", "3") or 3), 10))
    last_exc: Optional[BaseException] = None
    for i in range(attempts):
        probe_id = ""
        try:
            # write
            probe_id = svc.remember(run_id=probe_run_id, text=probe_text, metadata=probe_meta) or ""
            can_write = bool(probe_id)

            # search
            hits = svc.recall(
                f"token={probe_token}",
                top_k=10,
                filters={"project": proj, "type": "rule", "tag": "healthcheck", "run_id": probe_run_id},
            ) or []
            can_read = any(
                (probe_text in (getattr(h, "text", "") or "")) or (f"token={probe_token}" in (getattr(h, "text", "") or ""))
                for h in hits
            )

            # delete
            if probe_id and hasattr(svc, "forget"):
                svc.forget(ids=[probe_id])

            last_exc = None
            break
        except Exception as e:
            last_exc = e
            can_read = False
            try:
                if probe_id and hasattr(svc, "forget"):
                    svc.forget(ids=[probe_id])
            except Exception:
                pass
            time.sleep(min(0.2 * (i + 1), 1.0))

    if last_exc is not None:
        err = err or str(last_exc)

    # For in-memory backend, consider health OK if we can write.
    # Read probes can be brittle due to filtering logic and are not necessary
    # to establish basic availability.
    ok = bool(can_write) if backend != "mem0" else bool(can_read and can_write)

    # Expose degraded state loudly in /status.
    try:
        STATE.memory_ok = bool(ok)
        STATE.memory_error = ("" if ok else (err or "mem0 degraded"))
    except Exception:
        pass

    return {
        "ok": ok,
        "memory_backend": backend,
        "backend": backend,
        "can_read": bool(can_read),
        "can_write": bool(can_write),
        "project": proj,
        "error": err,
    }


@app.get("/health")
def health():
    try:
        with db() as conn:
            conn.execute("SELECT 1").fetchone()
        return {"status": "ok", "db": "ok"}
    except Exception as e:
        raise HTTPException(status_code=503, detail=f"db error: {e}")


@app.post("/monitor/start")
def monitor_start(request: Request):
    _require_admin(request)
    _ensure_monitor()
    if STATE.monitor.running:
        return {"ok": True, "message": "Already running"}

    def run():
        try:
            STATE.monitor.run_forever()
        except Exception as e:
            log_jsonl("logs/audit.jsonl", {"type": "monitor.crash", "error": str(e)})

    STATE.monitor.running = True
    STATE.monitor_thread = threading.Thread(target=run, daemon=True)
    STATE.monitor_thread.start()
    return {"ok": True, "message": "Monitoring started"}


@app.post("/monitor/pause")
def monitor_pause(request: Request):
    _require_admin(request)
    _ensure_monitor()
    STATE.monitor.pause()
    return {"ok": True, "message": "Paused"}


@app.post("/monitor/resume")
def monitor_resume(request: Request):
    _require_admin(request)
    _ensure_monitor()
    STATE.monitor.resume()
    return {"ok": True, "message": "Resumed"}


@app.post("/panic")
def panic(request: Request):
    _require_admin(request)
    log_jsonl("logs/audit.jsonl", {"type": "panic", "message": "User triggered panic"})
    if STATE.monitor is not None:
        STATE.monitor.stop()
    try:
        with db() as conn:
            _revoke_all(conn)
            conn.commit()
    except Exception:
        pass
    return {"ok": True, "message": "Panic executed (monitor stopped; session approvals cleared)"}


@app.post("/shutdown")
def shutdown(request: Request):
    _require_admin(request)
    log_jsonl("logs/audit.jsonl", {"type": "shutdown", "message": "User requested shutdown"})
    if STATE.monitor is not None:
        STATE.monitor.stop()
    return {"ok": True, "message": "Monitor stopped. Stop the API process (Ctrl+C) to fully exit."}


def _chat_context_from_runs(limit: int = 15) -> str:
    """Build agent run context for chat (prompts, status, outputs)."""
    try:
        with db() as conn:
            ensure_db_schema(conn)
            cur = conn.execute(
                """
                SELECT run_id, created_ts, status, attempt, prompt, stdout, stderr, error
                FROM agent_runs
                ORDER BY created_ts DESC
                LIMIT ?
                """,
                (limit,),
            )
            rows = cur.fetchall() or []
            cols = [d[0] for d in cur.description] if cur.description else []
            items = [dict(zip(cols, r)) for r in rows] if cols else []
    except Exception:
        return ""
    if not items:
        return ""
    lines = ["RECENT AGENT RUNS (for context):"]
    for r in items:
        prompt = (r.get("prompt") or "").strip()[:200]
        status = r.get("status") or ""
        stdout = (r.get("stdout") or "").strip()[:300]
        err = (r.get("error") or "").strip()[:150]
        lines.append(f"- Prompt: {prompt} | Status: {status}")
        if stdout:
            lines.append(f"  Output: {stdout}...")
        if err:
            lines.append(f"  Error: {err}")
    return "\n".join(lines)


@app.post("/chat", response_model=ChatResponse)
def chat(req: ChatRequest):
    """General chat with AI. Uses agent run history as context. No code execution."""
    key = (getattr(STATE.settings, "gemini_api_key", "") or os.getenv("GEMINI_API_KEY") or "").strip()
    model = (getattr(STATE.settings, "gemini_model", "") or os.getenv("GEMINI_MODEL") or "gemini-2.5-flash").strip()
    if not key:
        raise HTTPException(status_code=503, detail="GEMINI_API_KEY not configured")
    from google import genai
    client = genai.Client(api_key=key)
    run_ctx = _chat_context_from_runs(limit=15)
    system = (
        "You are a helpful assistant for the Spark Agent Console. The user can run code via the agent (which executes in a sandbox) or chat with you here for general questions, explanations, or planning.\n"
        "When the user asks general questions, explains ideas, or wants to discuss—answer directly. Do NOT suggest generating .html files or code unless they explicitly ask for it.\n"
        "You have context from recent agent runs below. Use it to answer questions about what was built, what failed, or what outputs were produced.\n\n"
        f"{run_ctx}\n\n"
        "Keep responses concise and helpful."
    )
    conv = []
    for m in (req.messages or []):
        role = (m.role or "user").lower()
        content = (m.content or "").strip()
        if not content:
            continue
        if role == "user":
            conv.append(f"User: {content}")
        else:
            conv.append(f"Assistant: {content}")
    new_msg = (req.message or "").strip()
    if not new_msg:
        raise HTTPException(status_code=400, detail="message is required")
    conv.append(f"User: {new_msg}")
    conv.append("Assistant:")
    prompt = f"{system}\n\nCONVERSATION:\n" + "\n".join(conv)
    try:
        resp = client.models.generate_content(model=model, contents=prompt)
        reply = (resp.text or "").strip()
    except Exception as e:
        raise HTTPException(status_code=502, detail=str(e))
    return ChatResponse(reply=reply)


@app.post("/assist", response_model=AssistResponse)
def assist():
    if STATE.ai is None:
        raise HTTPException(status_code=503, detail="AI summarizer not configured")
    with db() as conn:
        blocks = fetch_last_blocks(conn, limit=15)
    text = STATE.ai.assist_now(blocks)
    return AssistResponse(text=text)


@app.post("/daily", response_model=AssistResponse)
def daily():
    if STATE.ai is None:
        raise HTTPException(status_code=503, detail="AI summarizer not configured")
    today = date.today()
    with db() as conn:
        blocks = fetch_blocks_for_day(conn, today)
        summary = STATE.ai.daily_summary(blocks)
        upsert_daily_summary(conn, today, datetime.now(), summary)
    return AssistResponse(text=summary)
# UI
# -------------------------
@app.get("/ui", response_class=HTMLResponse)
def ui():
    html = """<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8"/>
  <title>Spark Agent Console</title>
  <meta name="viewport" content="width=device-width, initial-scale=1"/>
  <style>
    :root {
      color-scheme: dark light;
      --bg: #05060a;
      --bg-elevated: #10121b;
      --border-subtle: rgba(255,255,255,0.06);
      --border-strong: rgba(255,255,255,0.18);
      --fg: #f5f7ff;
      --fg-muted: #a0a4b8;
      --accent: #4f46e5;
      --accent-soft: rgba(79,70,229,0.12);
      --danger: #f97373;
      --mono: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, "Liberation Mono", "Courier New", monospace;
      --radius-lg: 12px;
    }
    * { box-sizing: border-box; }
    body {
      font-family: system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
      margin: 0;
      padding: 24px 16px 40px;
      background: radial-gradient(circle at top, #111827 0, #020617 55%, #000 100%);
      color: var(--fg);
      display: flex;
      justify-content: center;
    }
    .shell { width: 100%; max-width: 1080px; }
    h1, h2, h3 { margin: 0 0 8px; letter-spacing: -0.03em; }
    h1 { font-size: 1.9rem; }
    h2 { font-size: 1.25rem; margin-top: 20px; }
    p { margin: 4px 0 0; color: var(--fg-muted); font-size: 0.9rem; }
    .grid {
      display: grid;
      grid-template-columns: minmax(0, 2.1fr) minmax(0, 1.6fr);
      gap: 16px;
      margin-top: 18px;
    }
    @media (max-width: 900px) { .grid { grid-template-columns: minmax(0,1fr); } }
    .card {
      background: linear-gradient(145deg, rgba(15,23,42,0.96), rgba(15,23,42,0.85));
      border-radius: var(--radius-lg);
      border: 1px solid var(--border-subtle);
      box-shadow: 0 18px 45px rgba(0,0,0,0.65), 0 0 0 1px rgba(148,163,184,0.12);
      padding: 16px 16px 14px;
      backdrop-filter: blur(16px);
    }
    textarea {
      width: 100%;
      min-height: 130px;
      resize: vertical;
      padding: 10px 11px;
      border-radius: 10px;
      border: 1px solid var(--border-subtle);
      background: rgba(15,23,42,0.85);
      color: var(--fg);
      font: 0.9rem system-ui, sans-serif;
      outline: none;
    }
    textarea:focus {
      border-color: rgba(129,140,248,0.9);
      box-shadow: 0 0 0 1px rgba(129,140,248,0.8);
    }
    .toolbar {
      display: flex;
      flex-wrap: wrap;
      gap: 8px;
      margin-top: 10px;
      align-items: center;
      justify-content: space-between;
    }
    .toolbar-left, .toolbar-right {
      display: flex;
      flex-wrap: wrap;
      gap: 8px;
      align-items: center;
    }
    button {
      border: 1px solid transparent;
      border-radius: 999px;
      padding: 6px 11px;
      font-size: 0.86rem;
      font-weight: 500;
      cursor: pointer;
      background: rgba(15,23,42,0.95);
      color: var(--fg);
      display: inline-flex;
      align-items: center;
      gap: 6px;
      transition: background 0.12s ease, border-color 0.12s ease, transform 0.05s ease;
    }
    button.primary {
      background: linear-gradient(135deg, #4f46e5, #6366f1);
      border-color: rgba(191,219,254,0.55);
      box-shadow: 0 9px 28px rgba(79,70,229,0.55);
    }
    button:hover {
      transform: translateY(-0.5px);
      border-color: var(--border-strong);
      background: rgba(30,64,175,0.4);
    }
    button.primary:hover { background: linear-gradient(135deg, #6366f1, #4f46e5); }
    button:active { transform: translateY(0.5px) scale(0.99); box-shadow: none; }
    .badge {
      font-size: 0.68rem;
      text-transform: uppercase;
      letter-spacing: 0.08em;
      border-radius: 999px;
      padding: 3px 8px;
      border: 1px solid var(--border-subtle);
      background: rgba(15,23,42,0.8);
      color: var(--fg-muted);
    }
    pre {
      margin: 8px 0 0;
      background: #020617;
      color: #e5e7eb;
      border-radius: 10px;
      padding: 10px 11px;
      font-size: 0.8rem;
      font-family: var(--mono);
      max-height: 360px;
      overflow: auto;
      border: 1px solid var(--border-subtle);
    }
    .pill-row { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 6px; }
    .pill {
      font-size: 0.75rem;
      padding: 3px 7px;
      border-radius: 999px;
      border: 1px solid var(--border-subtle);
      color: var(--fg-muted);
      background: rgba(15,23,42,0.9);
    }
    .modal { display: none; position: fixed; z-index: 9999; left: 0; top: 0; width: 100%; height: 100%; overflow: auto; background: rgba(0,0,0,0.55); }
    .modal-content { background: linear-gradient(145deg, rgba(15,23,42,0.98), rgba(15,23,42,0.9)); margin: 6% auto; padding: 14px; border-radius: 12px; width: min(900px, 94%); box-shadow: 0 18px 45px rgba(0,0,0,0.65), 0 0 0 1px rgba(148,163,184,0.12); border: 1px solid var(--border-subtle); color: var(--fg); }
    .modal-header { display: flex; justify-content: space-between; align-items: center; gap: 10px; }
    .modal-title { font-weight: 700; font-size: 14px; }
    .modal-close { border: 0; background: transparent; font-size: 18px; cursor: pointer; color: var(--fg); }
    .modal-body { margin-top: 10px; max-height: 70vh; overflow: auto; }
    .tab-btn { margin: 0; }
    .tab-btn.primary { background: linear-gradient(135deg, #4f46e5, #6366f1); }
    .panel { width: 100%; }
  </style>
</head>
<body>
  <div class="shell">
    <header>
      <h1>Spark Agent Console</h1>
      <p>Run safe, auditable agent jobs locally. Inspect capabilities, memory, and history from a single panel.</p>
    </header>

    <div class="tabs" style="display:flex;gap:8px;margin-bottom:16px;border-bottom:1px solid var(--border-subtle);padding-bottom:8px;">
      <button id="tab-agent" class="tab-btn primary" onclick="switchTab('agent')">Agent</button>
      <button id="tab-chat" class="tab-btn" onclick="switchTab('chat')">Chat</button>
    </div>

    <div id="panel-agent" class="panel">
    <div class="grid">
      <section class="card">
        <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:4px;">
          <h2>Run agent</h2>
          <span class="badge">/agent/run</span>
        </div>
        <p>Send a prompt to the agent. Outputs are fully audited and subject to policy + capability gating.</p>

        <textarea id="prompt" placeholder="Describe the task you want Spark to perform..."></textarea>

        <div class="toolbar">
          <div class="toolbar-left">
            <button class="primary" onclick="runAgent()"><span>Run</span></button>
            <button onclick="runAgentMulti(3)"><span>Multi-candidate (3)</span></button>
            <button id="btn-grant-missing" style="display:none" onclick="grantMissing()" title="Grant all missing capabilities">
              <span>Grant missing</span>
            </button>
            <button id="btn-resume" style="display:none" onclick="resumeRun()" title="Execute after granting capabilities">
              <span>Resume</span>
            </button>
            <button onclick="showRunHistory()">History</button>
          </div>
          <div class="toolbar-right">
            <span class="pill">Status: <span id="status-pill">idle</span></span>
          </div>
        </div>

        <div class="card">
          <h2>Output</h2>
          <div class="toolbar">
            <div class="toolbar-left">
              <span class="badge">Status: <span id="status-pill">idle</span></span>
            </div>
          </div>
          <div id="artifact" style="display:none; margin-top: 10px;"></div>
          <div id="blocked-code-section" style="display:none; margin-top:12px; padding:12px; border-radius:10px; border:1px solid rgba(249,115,22,0.4); background:rgba(249,115,22,0.08);">
            <div class="blocked-code-label" style="font-weight:600; color:#fb923c; font-size:0.8rem; margin-bottom:8px;">Generated code (blocked)</div>
            <pre id="blocked-code" style="margin:0; font-size:0.8rem; max-height:240px; overflow:auto; white-space:pre-wrap; word-break:break-word;"></pre>
          </div>
          <pre id="out">// Response JSON will appear here</pre>
        </div>

        <div id="missing-caps" class="toolbar" style="margin-top:10px;"></div>
      </section>

      <aside class="card">
        <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:4px;">
          <h2>Operator tools</h2>
          <span class="badge">capabilities + memory</span>
        </div>
        <p>Inspect capability grants and memory usage. Use this to understand why a run is blocked or how learning behaves.</p>

        <div class="toolbar" style="margin-top:10px;">
          <div class="toolbar-left">
            <button onclick="listCaps()">Active capabilities</button>
            <button onclick="showMemSummary()">Memory snapshot</button>
          </div>
        </div>

        <div class="pill-row" style="margin-top:10px;">
          <span class="pill">fs / network / shell</span>
          <span class="pill">auto-learn: winner + important failures</span>
        </div>

        <h3 style="margin-top:14px;">Inspector</h3>
        <pre id="side-out">// Capabilities and memory stats will appear here</pre>
      </aside>
    </div>
    </div>

    <div id="panel-chat" class="panel" style="display:none;">
      <section class="card" style="max-width:800px;">
        <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:4px;">
          <h2>General chat</h2>
          <span class="badge">/chat</span>
        </div>
        <p>Chat with the AI for questions, explanations, or planning. Has full context from your agent runs. No code execution.</p>
        <div id="chat-messages" style="min-height:280px;max-height:400px;overflow-y:auto;background:#020617;border-radius:10px;padding:12px;margin-bottom:12px;border:1px solid var(--border-subtle);font-size:0.9rem;white-space:pre-wrap;"></div>
        <div style="display:flex;gap:8px;">
          <textarea id="chat-input" placeholder="Ask a question or chat... (Enter to send)" style="flex:1;min-height:60px;resize:vertical;" onkeydown="if(event.key==='Enter'&&!event.shiftKey){event.preventDefault();sendChat();}"></textarea>
          <button class="primary" onclick="sendChat()" style="align-self:flex-end;">Send</button>
        </div>
      </section>
    </div>
  </div>

  <div id="historyModal" class="modal" onclick="if(event.target.id==='historyModal'){closeModal('historyModal')}">
    <div class="modal-content" onclick="event.stopPropagation()">
      <div class="modal-header">
        <div class="modal-title">Run History</div>
        <button class="modal-close" onclick="closeModal('historyModal')">✕</button>
      </div>
      <div class="modal-body" id="historyBody"></div>
    </div>
  </div>

  <script src="/ui.js"></script>
</body>
</html>
"""

    return HTMLResponse(
        content=html,
        headers={
            "Cache-Control": "no-store, max-age=0",
            "Pragma": "no-cache",
            "Expires": "0",
        },
    )


# -------------------------
# Capability endpoints
# -------------------------
@app.get("/capabilities")
def capabilities_list():
    now_iso = _utc_now_iso()
    with db() as conn:
        _ensure_grants_table(conn)
        active = _list_active_grants(conn, now_iso)
    return {"now": now_iso, "active": active}


@app.post("/capabilities/grant")
def capabilities_grant(req: GrantRequest, request: Request):
    if not _capabilities_open_mode():
        _require_admin(request)
    cap = (req.capability or "").strip().lower()
    if cap not in {"fs", "workspace_fs", "network", "delete", "git", "shell"}:
        return {"ok": False, "error": f"Unknown capability: {cap}"}

    with db() as conn:
        _ensure_grants_table(conn)
        out = _grant_capability(conn, cap, req.ttl_minutes, reason=req.reason or "")
        conn.commit()

    log_jsonl("logs/audit.jsonl", {"type": "capability.grant", "capability": cap, "ttl_minutes": out["ttl_minutes"]})
    return {"ok": True, **out}


@app.post("/capabilities/revoke")
def capabilities_revoke(req: RevokeRequest, request: Request):
    if not _capabilities_open_mode():
        _require_admin(request)
    cap = (req.capability or "").strip().lower()
    with db() as conn:
        _ensure_grants_table(conn)
        _revoke_capability(conn, cap)
        conn.commit()
    log_jsonl("logs/audit.jsonl", {"type": "capability.revoke", "capability": cap})
    return {"ok": True}


@app.post("/capabilities/revoke_all")
def capabilities_revoke_all(request: Request):
    if not _capabilities_open_mode():
        _require_admin(request)
    with db() as conn:
        _ensure_grants_table(conn)
        _revoke_all(conn)
        conn.commit()
    log_jsonl("logs/audit.jsonl", {"type": "capability.revoke_all"})
    return {"ok": True}


# -------------------------
# Agent endpoints
# -------------------------
@app.get("/agent/history/{run_id}")
def agent_history(run_id: str):
    with db() as conn:
        attempts = get_attempts(conn, run_id)

    # Add rank_position while preserving chronological attempt order.
    ranked = _rank_attempt_rows(attempts)
    rank_map: dict[tuple[int, int, int], int] = {}
    for r in ranked:
        key = (int(r.get("attempt") or 0), int(r.get("candidate") or 1), int(r.get("candidate_attempt") or 1))
        rank_map[key] = int(r.get("rank_position") or 0)

    out: list[dict[str, Any]] = []
    for a in attempts:
        aa = dict(a)
        key = (int(aa.get("attempt") or 0), int(aa.get("candidate") or 1), int(aa.get("candidate_attempt") or 1))
        aa["rank_position"] = int(rank_map.get(key) or 0) or 1
        out.append(aa)

    return {"run_id": run_id, "attempts": out}


@app.get("/agent/run/{run_id}")
def agent_run_snapshot(run_id: str):
    with db() as conn:
        run = get_run(conn, run_id)
    if not run:
        raise HTTPException(status_code=404, detail="run_id not found")
    return {"ok": True, "run": run}


@app.get("/agent/runs")
def agent_runs(limit: int = Query(50)):
    """Recent agent runs for UI history."""
    with db() as conn:
        ensure_db_schema(conn)
        limit = max(1, min(int(limit or 50), 200))
        cur = conn.execute(
            """
            SELECT run_id, created_ts, status, attempt, cwd, prompt, stdout, stderr, error
            FROM agent_runs
            ORDER BY created_ts DESC
            LIMIT ?
            """,
            (limit,),
        )
        rows = cur.fetchall() or []
        cols = [d[0] for d in cur.description] if cur.description else []
        items = [dict(zip(cols, r)) for r in rows] if cols else []
    return {"items": items}


@app.get("/agent/winner/{run_id}")
def agent_winner(run_id: str):
    """
    CRITICAL FIX:
      Do NOT "match by (candidate, score)" because that can return the wrong attempt.
      Always compute winner using deterministic ordering.
    """
    with db() as conn:
        ensure_db_schema(conn)
        run = get_run(conn, run_id)
        if not run:
            raise HTTPException(status_code=404, detail="run_id not found")

        winner = get_winner_attempt(conn, run_id)
        if not winner:
            raise HTTPException(status_code=404, detail="run_id has no attempts")
        return winner


@app.get("/agent/winner_reason/{run_id}", response_model=WinnerReasonResponse)
def agent_winner_reason(run_id: str):
    with db() as conn:
        winner = get_winner_attempt(conn, run_id)

    if not winner:
        raise HTTPException(status_code=404, detail="run_id not found")

    raw = winner.get("outcome_reason") or "{}"
    try:
        parsed = json.loads(raw) if isinstance(raw, str) else (raw or {})
        if not isinstance(parsed, dict):
            parsed = {"value": parsed}
    except Exception:
        parsed = {"kind": "unknown", "primary": "unparseable_outcome_reason"}

    return WinnerReasonResponse(
        run_id=run_id,
        candidate=int(winner.get("candidate") or 1),
        candidate_score=int(winner.get("candidate_score") or 0),
        outcome_reason=parsed,
        outcome_reason_raw=raw if parsed.get("primary") == "unparseable_outcome_reason" else None,
    )


@app.get("/agent/ranking/{run_id}", response_model=AgentRankingResponse)
def agent_ranking(run_id: str):
    with db() as conn:
        run = get_run(conn, run_id)
        if not run:
            raise HTTPException(status_code=404, detail="run_id not found")
        rows = get_ranked_attempts(conn, run_id)

    ranking: list[AgentRankingItem] = []
    for i, r in enumerate(rows, start=1):
        raw = r.get("outcome_reason") or "{}"
        try:
            parsed = json.loads(raw) if isinstance(raw, str) else (raw or {})
        except Exception:
            parsed = {}

        rank_pos = r.get("rank_position")
        try:
            rank_pos_i = int(rank_pos) if rank_pos is not None else 0
        except Exception:
            rank_pos_i = 0
        if rank_pos_i <= 0:
            rank_pos_i = i

        ranking.append(
            AgentRankingItem(
                rank_position=rank_pos_i,
                attempt=int(r.get("attempt") or 0),
                candidate=int(r.get("candidate") or 1),
                candidate_attempt=int(r.get("candidate_attempt") or 1),
                candidate_score=int(r.get("candidate_score") or 0),
                status=str(r.get("status") or ""),
                outcome_reason=parsed if isinstance(parsed, dict) else {},
            )
        )

    return AgentRankingResponse(run_id=run_id, ranking=ranking)


@app.get("/agent/attempt/{run_id}/{attempt}")
def agent_attempt(run_id: str, attempt: int, request: Request):
    _require_admin(request)

    with db() as conn:
        run = get_run(conn, run_id)
        if not run:
            raise HTTPException(status_code=404, detail="run_id not found")
        row = get_attempt(conn, run_id, int(attempt))

    if not row:
        raise HTTPException(status_code=404, detail="attempt not found")

    for k in ("warnings", "approvals"):
        v = row.get(k)
        if isinstance(v, str):
            try:
                row[k] = json.loads(v)
            except Exception:
                pass

    v = row.get("outcome_reason")
    if isinstance(v, str):
        try:
            row["outcome_reason"] = json.loads(v)
        except Exception:
            row["outcome_reason"] = {}

    return row


@app.get("/agent/status/{run_id}", response_model=AgentRunResponse)
def agent_status(run_id: str):
    with db() as conn:
        run = get_run(conn, run_id)
        if not run:
            raise HTTPException(status_code=404, detail="run_id not found")

        cancel_req = False
        try:
            r = conn.execute(
                "SELECT cancel_requested FROM job_queue WHERE run_id=? LIMIT 1",
                (run_id,),
            ).fetchone()
            if r is not None:
                cancel_req = bool(int(r[0] or 0) == 1)
        except Exception:
            cancel_req = False

        try:
            winner_attempt = get_winner_attempt(conn, run_id)
        except Exception:
            winner_attempt = None

        warnings = json.loads(run.get("warnings") or "[]")
        status = (run.get("status") or "").strip()
        saved_cwd = (run.get("cwd") or "").strip()

    needs_full = classify_warnings(warnings)

    if needs_full.get("policy_block"):
        return AgentRunResponse(
            run_id=run_id,
            status=STATUS_BLOCKED,
            attempt=int(run.get("attempt") or 0),
            cwd=saved_cwd,
            cancel_requested=cancel_req,
            warnings=warnings,
            needs_approval=_approvable_needs(needs_full),
            missing_capabilities=[],
            stdout=run.get("stdout") or "",
            stderr=run.get("stderr") or "",
            error=run.get("error") or "",
            blocked_reason="policy_violation",
            failed_reason="policy_block",
            generated_code=run.get("code") or "",
            artifacts=_artifacts_from_run(run),
            winner_candidate=run.get("winner_candidate"),
            candidates_total=run.get("candidates_total"),
            winner_score=run.get("winner_score"),
            winner_reason={},
            winner_reason_primary="",
        )

    needs = _approvable_needs(needs_full)
    caps = _needs_to_caps(needs)

    now_iso = _utc_now_iso()
    with db() as conn:
        granted = {cap: _has_grant_for_cap(conn, cap, now_iso) for cap in caps}
    missing = [cap for cap in caps if not granted.get(cap, False)]

    winner_reason: dict = {}
    winner_reason_primary = ""
    if winner_attempt:
        raw = winner_attempt.get("outcome_reason")
        if raw:
            try:
                winner_reason = json.loads(raw) if isinstance(raw, str) else (raw or {})
            except Exception:
                winner_reason = {}
        if isinstance(winner_reason, dict):
            winner_reason_primary = str(winner_reason.get("primary") or "")

    return AgentRunResponse(
        run_id=run_id,
        status=status,
        attempt=int(run.get("attempt") or 0),
        cwd=saved_cwd,
        cancel_requested=cancel_req,
        warnings=warnings,
        needs_approval=needs if status == STATUS_NEEDS else {},
        missing_capabilities=_expand_missing_caps_for_compat(missing) if status == STATUS_NEEDS else [],
        stdout=run.get("stdout") or "",
        stderr=run.get("stderr") or "",
        error=run.get("error") or "",
        blocked_reason="policy_violation" if status == STATUS_BLOCKED else "",
        failed_reason="exhausted_retries" if status == STATUS_FAILED and (run.get("error") or "").startswith("Failed after") else "",
        generated_code=(run.get("code") or "") if status in {STATUS_BLOCKED, STATUS_FAILED} else "",
        artifacts=_artifacts_from_run(run),
        winner_candidate=run.get("winner_candidate"),
        candidates_total=run.get("candidates_total"),
        winner_score=run.get("winner_score"),
        winner_reason=winner_reason,
        winner_reason_primary=winner_reason_primary,
    )


@app.get("/agent/wait/{run_id}", response_model=AgentRunResponse)
def agent_wait(
    run_id: str,
    timeout_seconds: int = Query(25, ge=1, le=60),
    poll_ms: int = Query(250, ge=50, le=2000),
):
    terminal = {STATUS_SUCCESS, STATUS_FAILED, STATUS_NEEDS, STATUS_BLOCKED, STATUS_CANCELED}
    deadline = time.monotonic() + float(timeout_seconds or 0)
    while True:
        snap = agent_status(run_id)
        if (snap.status or "").strip() in terminal:
            return snap
        if time.monotonic() >= deadline:
            return snap
        time.sleep(float(poll_ms) / 1000.0)


@app.post("/agent/cancel/{run_id}")
def agent_cancel(run_id: str):
    now = _now()
    with db() as conn:
        ensure_db_schema(conn)
        _ensure_job_queue_table(conn)

        row = conn.execute(
            "SELECT status FROM job_queue WHERE run_id=? LIMIT 1",
            (run_id,),
        ).fetchone()

        if row is None:
            run = get_run(conn, run_id)
            if not run:
                raise HTTPException(status_code=404, detail="run_id not found")
            snap = dict(run)
            snap["status"] = STATUS_CANCELED
            snap["created_ts"] = snap.get("created_ts") or now
            _save_run(conn, snap)
            conn.commit()
            return {"ok": True, "run_id": run_id, "status": STATUS_CANCELED, "canceled_mode": "run_only"}

        q_status = str(row[0] or "").strip()

        if q_status == "queued":
            conn.execute(
                """
                UPDATE job_queue
                SET status='canceled',
                    cancel_requested=1,
                    finished_ts=?,
                    locked_by=NULL,
                    locked_ts=NULL
                WHERE run_id=? AND status='queued'
                """,
                (now, run_id),
            )

            run = get_run(conn, run_id)
            if run:
                snap = dict(run)
                snap["status"] = STATUS_CANCELED
                snap["created_ts"] = snap.get("created_ts") or now
                _save_run(conn, snap)

            conn.commit()
            return {"ok": True, "run_id": run_id, "status": STATUS_CANCELED, "canceled_mode": "queued_immediate"}

        if q_status == "running":
            conn.execute(
                "UPDATE job_queue SET cancel_requested=1 WHERE run_id=? AND status='running'",
                (run_id,),
            )
            conn.commit()
            return {"ok": True, "run_id": run_id, "status": "running", "canceled_mode": "running_requested"}

        conn.commit()
        return {"ok": True, "run_id": run_id, "status": q_status, "canceled_mode": "noop"}


@app.get("/agent/runs")
def agent_runs(limit: int = Query(50, ge=1, le=200)):
    with db() as conn:
        runs = list_runs(conn, limit=limit)
    return {"count": len(runs), "runs": runs}


# -------------------------
# Memory endpoints
# -------------------------
@app.post("/memory/remember")
def memory_remember(req: MemoryRememberRequest, x_admin_token: Optional[str] = Header(None, alias="X-Admin-Token")):
    _require_memory_admin(x_admin_token)

    svc = STATE.memory
    if svc is None:
        return {"ok": False, "error": "memory not configured"}

    rid = (req.run_id or "").strip() or f"manual:{uuid.uuid4().hex[:8]}"

    md = dict(req.metadata or {})
    md.setdefault("project", getattr(STATE.settings, "mem_project", "spark") or "spark")
    md.setdefault("version", 1)
    md.setdefault("type", (md.get("type") or "rule"))

    mid = _memory_remember(run_id=rid, text=req.text, metadata=md, source="operator_endpoint")
    if not mid:
        raise HTTPException(status_code=503, detail="memory remember failed")

    event_type = "memory.remember.manual" if rid.startswith("manual:") else "memory.remember"
    log_jsonl(
        "logs/audit.jsonl",
        {
            "type": event_type,
            "id": mid,
            "run_id": rid,
            "mem_type": md.get("type"),
            "tags": (md.get("tags") if isinstance(md.get("tags"), list) else []),
        },
    )
    return {"ok": True, "id": mid, "run_id": rid}


@app.get("/memory/recall")
def memory_recall_get(
    q: str = Query("", description="search query"),
    top_k: int = Query(5, ge=1, le=20),
    project: Optional[str] = Query(None),
    mem_type: Optional[str] = Query(None),
    tag: Optional[str] = Query(None),
):
    svc = STATE.memory
    if svc is None:
        return {"ok": False, "error": "memory not configured", "count": 0, "items": []}

    q = (q or "").strip()
    # Endpoints use 'mem_type' param but we normalize to 'type' for the service
    filters: dict[str, Any] = {}
    if project:
        filters["project"] = project
    if mem_type:
        filters["type"] = mem_type
    if tag:
        filters["tag"] = tag

    items = svc.recall(q, top_k=top_k, filters=(filters or None)) or []
    try:
        log_jsonl(
            "logs/audit.jsonl",
            {
                "type": "memory.recall",
                "backend": getattr(STATE, "memory_backend", "") or "unknown",
                "project": (filters.get("project") if isinstance(filters, dict) else None) or _mem_project(),
                "mem_type": (filters.get("type") if isinstance(filters, dict) else None) or "",
                "tag": (filters.get("tag") if isinstance(filters, dict) else None) or "",
                "top_k": int(top_k or 0),
                "query": (q or "")[:80],
                "count": len(items),
            },
        )
    except Exception:
        pass
    return {"ok": True, "count": len(items), "items": [{"id": r.id, "text": r.text, "metadata": r.metadata, "created_ts": r.created_ts} for r in items]}


class MemoryRecallRequest(BaseModel):
    query: str = Field(default="", description="search query")
    top_k: int = 10
    filters: dict = Field(default_factory=dict)


@app.post("/memory/recall")
@app.post("/memory/recall/query")
def memory_recall_post(req: MemoryRecallRequest):
    _ensure_state_initialized()
    svc = STATE.memory
    if svc is None:
        return {"ok": False, "error": "memory not configured", "count": 0, "items": []}

    q = (req.query or "").strip()
    items = svc.recall(q, top_k=int(req.top_k or 10), filters=(req.filters or {})) or []

    normalized: list[dict[str, Any]] = []
    for it in items:
        if hasattr(it, "id"):
            normalized.append(
                {
                    "id": getattr(it, "id", None),
                    "text": getattr(it, "text", ""),
                    "metadata": getattr(it, "metadata", {}) or {},
                    "created_ts": getattr(it, "created_ts", None),
                }
            )
        else:
            try:
                d = dict(it)
            except Exception:
                d = {"text": str(it)}
            normalized.append(d)

    return {"ok": True, "count": len(normalized), "items": normalized}


@app.get("/memory/stats")
def memory_stats():
    _ensure_state_initialized()
    svc = STATE.memory
    if svc is None:
        return {"ok": False, "error": "memory not configured"}

    proj = _mem_project()

    # Prefer the local memory_index table, which tracks all persisted
    # memories and is backend-agnostic. This avoids abusing search as a
    # stats mechanism and remains cheap even as memory grows.
    summary: dict[str, Any] = {}
    try:
        with connect(STATE.db_path) as conn:
            for t in ("rule", "failure", "success"):
                try:
                    row = (
                        conn.execute(
                            """
                            SELECT COUNT(*) AS c
                            FROM memory_index
                            WHERE project = ? AND type = ?
                            """,
                            (proj, t),
                        ).fetchone()
                        or (0,)
                    )
                    summary[t] = {"count": int(row[0] or 0)}
                except Exception:
                    summary[t] = {"count": 0}
    except Exception:
        # Fallback: if memory_index is unavailable for some reason, keep the
        # old behavior but scoped, accepting that counts may be approximate.
        for t in ("rule", "failure", "success"):
            try:
                items = svc.recall("", top_k=200, filters={"project": proj, "type": t}) or []
                summary[t] = {"count": len(items)}
            except Exception:
                summary[t] = {"count": 0}

    return {"ok": True, "project": proj, "types": summary}


class MemoryForgetRequest(BaseModel):
    id: Optional[str] = None
    ids: Optional[list[str]] = None
    filters: dict = Field(default_factory=dict)


class MemoryPromoteRequest(BaseModel):
    id: str
    to_type: str = "rule"


class MemoryDisableRequest(BaseModel):
    id: str


class MemoryReviewApproveRequest(BaseModel):
    ids: list[str] = Field(default_factory=list)
    promote_to_type: Optional[str] = None


class MemoryReviewRejectRequest(BaseModel):
    ids: list[str] = Field(default_factory=list)
    reason: str = "operator_reject"


@app.post("/memory/forget")
def memory_forget(req: MemoryForgetRequest, x_admin_token: Optional[str] = Header(None, alias="X-Admin-Token")):
    _require_memory_admin(x_admin_token)

    svc = STATE.memory
    if svc is None:
        return {"ok": False, "error": "memory not configured"}

    ids_list: list[str] = []
    if req.id:
        ids_list = [req.id.strip()]
    elif req.ids:
        ids_list = [i.strip() for i in req.ids if isinstance(i, str) and i.strip()]

    filters = req.filters or {}
    filters = filters if isinstance(filters, dict) else {}

    # Resolve IDs via index if caller provided filters but no explicit IDs.
    if (not ids_list) and any(filters.get(k) for k in ("project", "type", "run_id", "tag", "backend", "active", "dedupe_key")):
        try:
            clauses: list[str] = []
            params: list[Any] = []

            for key, col in (
                ("project", "project"),
                ("type", "type"),
                ("run_id", "run_id"),
                ("backend", "backend"),
                ("dedupe_key", "dedupe_key"),
            ):
                v = filters.get(key)
                if isinstance(v, str) and v.strip():
                    clauses.append(f"{col} = ?")
                    params.append(v.strip())

            if "active" in filters and filters.get("active") is not None:
                av = filters.get("active")
                if isinstance(av, bool):
                    clauses.append("active = ?")
                    params.append(1 if av else 0)
                elif isinstance(av, (int, float)):
                    clauses.append("active = ?")
                    params.append(1 if int(av) != 0 else 0)
                elif isinstance(av, str) and av.strip():
                    clauses.append("active = ?")
                    params.append(0 if av.strip().lower() in {"0", "false", "no", "off"} else 1)

            tag = filters.get("tag")
            if isinstance(tag, str) and tag.strip():
                clauses.append("tags_json LIKE ?")
                params.append(f"%\"{tag.strip()}\"%")

            if clauses:
                where = " AND ".join(clauses)
                with db() as conn:
                    ensure_db_schema(conn)
                    rows = conn.execute(
                        f"SELECT id FROM memory_index WHERE {where}",
                        params,
                    ).fetchall()
                ids_list = [str(r[0]) for r in rows if r and r[0]]
        except Exception:
            ids_list = []

    if not ids_list:
        return {"ok": True, "requested": 0, "backend_deleted": 0, "index_deleted": 0, "message": "no ids resolved"}

    backend_deleted = 0
    if hasattr(svc, "forget"):
        try:
            backend_deleted = int(svc.forget(ids=ids_list, filters=None) or 0)
        except Exception:
            backend_deleted = 0

    index_deleted = _memory_index_delete(ids=ids_list)
    return {"ok": True, "requested": len(ids_list), "backend_deleted": backend_deleted, "index_deleted": index_deleted}


@app.get("/memory/get/{mid}")
def memory_get(mid: str, x_admin_token: Optional[str] = Header(None, alias="X-Admin-Token")):
    _require_memory_admin(x_admin_token)
    rec = _memory_index_get((mid or "").strip())
    if not rec:
        raise HTTPException(status_code=404, detail="not_found")
    return {"ok": True, **rec}


@app.get("/memory/review")
def memory_review_list(
    status: str = Query("pending"),
    project: Optional[str] = Query(None),
    mem_type: Optional[str] = Query(None, alias="type"),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0, le=100000),
    x_admin_token: Optional[str] = Header(None, alias="X-Admin-Token"),
):
    _require_memory_admin(x_admin_token)
    items = _review_list(status=status, project=project, mem_type=mem_type, limit=int(limit), offset=int(offset))
    return {"ok": True, "count": len(items), "items": items, "limit": int(limit), "offset": int(offset)}


@app.post("/memory/review/approve")
def memory_review_approve(req: MemoryReviewApproveRequest, request: Request, x_admin_token: Optional[str] = Header(None, alias="X-Admin-Token")):
    _require_memory_admin(x_admin_token)
    _ensure_state_initialized()

    ids = [i.strip() for i in (req.ids or []) if isinstance(i, str) and i.strip()]
    if not ids:
        return {"ok": True, "requested": 0, "approved": 0, "failed": 0, "results": []}

    promote_to_type = (req.promote_to_type or "").strip().lower() if req.promote_to_type is not None else ""
    if promote_to_type and promote_to_type not in {"rule", "success", "failure"}:
        raise HTTPException(status_code=400, detail="invalid promote_to_type")

    reviewer = getattr(getattr(request, "state", None), "request_id", None) or "operator"

    items = _review_get_items(ids)
    by_id = {str(it.get("id")): it for it in (items or []) if isinstance(it, dict)}

    approved = 0
    failed = 0
    results: list[dict[str, Any]] = []

    for qid in ids:
        it = by_id.get(qid)
        if not it:
            failed += 1
            results.append({"id": qid, "ok": False, "error": "not_found"})
            continue

        if (it.get("status") or "").strip().lower() != "pending":
            failed += 1
            results.append({"id": qid, "ok": False, "error": "not_pending"})
            continue

        md = dict(it.get("metadata") or {})
        if promote_to_type:
            md["type"] = promote_to_type

        try:
            mid = _memory_remember(run_id=str(it.get("run_id") or ""), text=str(it.get("text") or ""), metadata=md, source="review_approve")
            if not mid:
                failed += 1
                results.append({"id": qid, "ok": False, "error": "remember_failed"})
                continue

            _review_set_status(ids=[qid], status="approved", reviewer=reviewer)
            approved += 1
            results.append({"id": qid, "ok": True, "memory_id": mid})
            log_jsonl(
                "logs/audit.jsonl",
                {"type": "memory.review.approve", "queue_id": qid, "memory_id": mid, "run_id": str(it.get("run_id") or ""), "auto": False},
            )
        except Exception as e:
            failed += 1
            results.append({"id": qid, "ok": False, "error": str(e) or "approve_failed"})

    return {"ok": True, "requested": len(ids), "approved": approved, "failed": failed, "results": results}


@app.post("/memory/review/reject")
def memory_review_reject(req: MemoryReviewRejectRequest, request: Request, x_admin_token: Optional[str] = Header(None, alias="X-Admin-Token")):
    _require_memory_admin(x_admin_token)
    ids = [i.strip() for i in (req.ids or []) if isinstance(i, str) and i.strip()]
    if not ids:
        return {"ok": True, "requested": 0, "rejected": 0}

    reviewer = getattr(getattr(request, "state", None), "request_id", None) or "operator"
    reason = (req.reason or "").strip() or "operator_reject"
    updated = _review_set_status(ids=ids, status="rejected", reviewer=reviewer, reason=reason)
    for qid in ids:
        try:
            log_jsonl("logs/audit.jsonl", {"type": "memory.review.reject", "queue_id": qid, "reason": reason, "reviewer": reviewer})
        except Exception:
            pass
    return {"ok": True, "requested": len(ids), "rejected": int(updated or 0)}


@app.get("/memory/index")
def memory_index(
    project: Optional[str] = Query(None),
    type: Optional[str] = Query(None, alias="type"),
    tag: Optional[str] = Query(None),
    run_id: Optional[str] = Query(None),
    backend: Optional[str] = Query(None),
    active: Optional[str] = Query(None),
    dedupe_key: Optional[str] = Query(None),
    include_text: int = Query(0, ge=0, le=1),
    preview_chars: int = Query(140, ge=0, le=500),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0, le=100000),
    x_admin_token: Optional[str] = Header(None, alias="X-Admin-Token"),
):
    _require_memory_admin(x_admin_token)

    clauses: list[str] = []
    params: list[Any] = []

    def _eq(col: str, v: Optional[str]):
        if isinstance(v, str) and v.strip():
            clauses.append(f"{col} = ?")
            params.append(v.strip())

    _eq("project", project)
    _eq("type", type)
    _eq("run_id", run_id)
    _eq("backend", backend)
    _eq("dedupe_key", dedupe_key)

    if isinstance(tag, str) and tag.strip():
        clauses.append("tags_json LIKE ?")
        params.append(f"%\"{tag.strip()}\"%")

    if active is not None:
        av = str(active).strip().lower()
        if av in {"1", "true", "yes", "on"}:
            clauses.append("active = 1")
        elif av in {"0", "false", "no", "off"}:
            clauses.append("active = 0")

    where = ("WHERE " + " AND ".join(clauses)) if clauses else ""

    with db() as conn:
        ensure_db_schema(conn)
        rows = conn.execute(
            f"""
            SELECT id, backend, project, type, run_id, tags_json, created_ts, metadata_json, text, active, dedupe_key
            FROM memory_index
            {where}
            ORDER BY created_ts DESC
            LIMIT ? OFFSET ?
            """,
            [*params, int(limit), int(offset)],
        ).fetchall()

    out: list[dict[str, Any]] = []
    pchars = int(preview_chars or 0)
    for r in rows:
        full_text = r[8] or ""
        preview = (full_text[:pchars] if pchars > 0 else "")
        item = {
            "id": r[0],
            "backend": r[1],
            "project": r[2],
            "type": r[3],
            "run_id": r[4],
            "tags": json.loads(r[5] or "[]"),
            "created_ts": r[6],
            "active": bool(int(r[9] or 0)),
            "dedupe_key": r[10] or "",
            "text_preview": preview,
        }
        if int(include_text or 0) == 1:
            item["text"] = full_text
        out.append(item)

    return {"ok": True, "count": len(out), "items": out, "limit": int(limit), "offset": int(offset)}


@app.get("/memory/list")
def memory_list(
    project: Optional[str] = Query(None),
    type: Optional[str] = Query(None, alias="type"),
    tag: Optional[str] = Query(None),
    run_id: Optional[str] = Query(None),
    backend: Optional[str] = Query(None),
    active: Optional[str] = Query(None),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0, le=100000),
    dedupe_key: Optional[str] = Query(None),
    x_admin_token: Optional[str] = Header(None, alias="X-Admin-Token"),
):
    _require_memory_admin(x_admin_token)

    clauses: list[str] = []
    params: list[Any] = []

    def _eq(col: str, v: Optional[str]):
        if isinstance(v, str) and v.strip():
            clauses.append(f"{col} = ?")
            params.append(v.strip())

    _eq("project", project)
    _eq("type", type)
    _eq("run_id", run_id)
    _eq("backend", backend)
    _eq("dedupe_key", dedupe_key)

    if isinstance(tag, str) and tag.strip():
        clauses.append("tags_json LIKE ?")
        params.append(f"%\"{tag.strip()}\"%")

    if active is not None:
        av = str(active).strip().lower()
        if av in {"1", "true", "yes", "on"}:
            clauses.append("active = 1")
        elif av in {"0", "false", "no", "off"}:
            clauses.append("active = 0")

    where = ("WHERE " + " AND ".join(clauses)) if clauses else ""

    with db() as conn:
        ensure_db_schema(conn)
        rows = conn.execute(
            f"""
            SELECT id, backend, project, type, run_id, tags_json, created_ts, metadata_json, text, active, dedupe_key
            FROM memory_index
            {where}
            ORDER BY created_ts DESC
            LIMIT ? OFFSET ?
            """,
            [*params, int(limit), int(offset)],
        ).fetchall()

    out: list[dict[str, Any]] = []
    for r in rows:
        out.append(
            {
                "id": r[0],
                "backend": r[1],
                "project": r[2],
                "type": r[3],
                "run_id": r[4],
                "tags": json.loads(r[5] or "[]"),
                "created_ts": r[6],
                "metadata": json.loads(r[7] or "{}"),
                "text": r[8] or "",
                "active": bool(int(r[9] or 0)),
                "dedupe_key": r[10] or "",
            }
        )
    return {"ok": True, "count": len(out), "items": out, "limit": int(limit), "offset": int(offset)}


@app.get("/memory/rules")
def memory_rules(
    q: str = Query(""),
    top_k: int = Query(50, ge=1, le=200),
):
    svc = STATE.memory
    if svc is None:
        return {"ok": False, "error": "memory not configured", "count": 0, "items": []}
    proj = _mem_project()
    items = svc.recall(q or "", top_k=top_k, filters={"project": proj, "type": "rule"}) or []
    return {"ok": True, "count": len(items), "items": [{"id": r.id, "text": r.text, "metadata": r.metadata, "created_ts": r.created_ts} for r in items]}


@app.post("/memory/promote")
def memory_promote(req: MemoryPromoteRequest, x_admin_token: Optional[str] = Header(None, alias="X-Admin-Token")):
    _require_memory_admin(x_admin_token)

    svc = STATE.memory
    if svc is None:
        return {"ok": False, "error": "memory not configured"}

    proj = _mem_project()
    to_type = (req.to_type or "rule").strip().lower()
    if to_type not in {"rule", "failure", "success"}:
        return {"ok": False, "error": f"invalid to_type: {to_type}"}

    idx = _memory_index_get(req.id)
    if idx is None or (idx.get("project") != proj):
        return {"ok": False, "error": "not_found"}

    md = dict(idx.get("metadata") or {})
    md["type"] = to_type
    tags = md.get("tags")
    if not isinstance(tags, list):
        tags = []
    if "promoted" not in tags:
        tags.append("promoted")
    md["tags"] = tags

    # Store promoted copy (normalized + deduped).
    _memory_remember(run_id=str(md.get("run_id") or "manual:promote"), text=str(idx.get("text") or ""), metadata=md, source="operator_endpoint")

    log_jsonl("logs/audit.jsonl", {"type": "memory.promote", "from_id": req.id, "to_type": to_type})
    return {"ok": True}


@app.post("/memory/disable")
def memory_disable(req: MemoryDisableRequest, x_admin_token: Optional[str] = Header(None, alias="X-Admin-Token")):
    _require_memory_admin(x_admin_token)

    svc = STATE.memory
    if svc is None:
        return {"ok": False, "error": "memory not configured"}

    proj = _mem_project()
    idx = _memory_index_get(req.id)
    if idx is None or (idx.get("project") != proj):
        return {"ok": False, "error": "not_found"}

    # Mark inactive by writing an inactive shadow (so recall context can skip it).
    md = dict(idx.get("metadata") or {})
    md["active"] = False
    tags = md.get("tags")
    if not isinstance(tags, list):
        tags = []
    if "disabled" not in tags:
        tags.append("disabled")
    md["tags"] = tags
    _memory_remember(run_id=str(md.get("run_id") or "manual:disable"), text=str(idx.get("text") or ""), metadata=md, source="operator_endpoint")

    deleted = 0
    if hasattr(svc, "forget"):
        try:
            deleted = svc.forget(ids=[req.id])
        except Exception:
            deleted = 0

    log_jsonl("logs/audit.jsonl", {"type": "memory.disable", "id": req.id, "deleted": deleted})
    return {"ok": True, "deleted": deleted}


@app.get("/memory/export")
def memory_export(
    project: Optional[str] = Query(None),
    mem_type: Optional[str] = Query(None),
    top_k: int = Query(500, ge=1, le=5000),
    x_admin_token: Optional[str] = Header(None, alias="X-Admin-Token"),
):
    _require_memory_admin(x_admin_token)

    svc = STATE.memory
    if svc is None:
        raise HTTPException(status_code=503, detail="memory not configured")

    filters: dict[str, Any] = {"project": project or _mem_project()}
    if mem_type:
        filters["type"] = mem_type

    items = svc.recall("", top_k=top_k, filters=filters) or []
    lines: list[str] = []
    for r in items:
        lines.append(
            json.dumps(
                {"id": r.id, "text": r.text, "metadata": r.metadata, "created_ts": r.created_ts},
                ensure_ascii=False,
            )
        )
    body = "\n".join(lines) + ("\n" if lines else "")
    return PlainTextResponse(content=body, media_type="application/jsonl")


class MemoryImportRequest(BaseModel):
    jsonl: str


@app.post("/memory/import")
def memory_import(req: MemoryImportRequest, x_admin_token: Optional[str] = Header(None, alias="X-Admin-Token")):
    _require_memory_admin(x_admin_token)

    svc = STATE.memory
    if svc is None:
        return {"ok": False, "error": "memory not configured"}

    imported = 0
    errors: list[str] = []
    for line in (req.jsonl or "").splitlines():
        s = (line or "").strip()
        if not s:
            continue
        try:
            obj = json.loads(s)
            text = str(obj.get("text") or "")
            md = obj.get("metadata") or {}
            if not isinstance(md, dict):
                md = {}
            rid = str(md.get("run_id") or "manual:import")
            _memory_remember(run_id=rid, text=text, metadata=md, source="operator_endpoint")
            imported += 1
        except Exception as e:
            errors.append(str(e))

    log_jsonl("logs/audit.jsonl", {"type": "memory.import", "imported": imported, "errors": len(errors)})
    return {"ok": True, "imported": imported, "errors": errors[:5]}


# -------------------------
# Remaining endpoints
# -------------------------
@app.get("/agent/needs/{run_id}")
def agent_needs(run_id: str):
    with db() as conn:
        run = get_run(conn, run_id)
    if not run:
        raise HTTPException(status_code=404, detail="run_id not found")

    warnings = json.loads(run.get("warnings") or "[]")
    needs_full = classify_warnings(warnings)

    if needs_full.get("policy_block"):
        return {
            "run_id": run_id,
            "policy_block": True,
            "needs": _approvable_needs(needs_full),
            "missing_capabilities": [],
        }

    needs = _approvable_needs(needs_full)
    caps = _needs_to_caps(needs)

    now_iso = _utc_now_iso()
    with db() as conn:
        granted = {cap: _has_grant_for_cap(conn, cap, now_iso) for cap in caps}
    missing = [cap for cap in caps if not granted.get(cap, False)]

    return {
        "run_id": run_id,
        "policy_block": False,
        "needs": needs,
        "missing_capabilities": _expand_missing_caps_for_compat(missing),
    }


@app.post("/agent/rerun_last_needs", response_model=AgentRunResponse)
def agent_rerun_last_needs():
    with db() as conn:
        last = get_last_needs_approval(conn)

    if not last:
        return AgentRunResponse(run_id="", status=STATUS_FAILED, error="No pending approvals", failed_reason="not_found")

    return agent_rerun(last["run_id"])


@app.post("/agent/rerun/{run_id}", response_model=AgentRunResponse)
def agent_rerun(run_id: str):
    with db() as conn:
        run = get_run(conn, run_id)

    if not run:
        return AgentRunResponse(run_id=run_id, status=STATUS_FAILED, error="run_id not found", failed_reason="not_found")

    code = run.get("code") or ""
    prompt = run.get("prompt") or ""
    saved_cwd = (run.get("cwd") or "").strip()

    warnings = json.loads(run.get("warnings") or "[]")
    needs_full = classify_warnings(warnings)

    if needs_full.get("policy_block"):
        return policy_blocked_response(
            run_id=run_id,
            attempt=int(run.get("attempt") or 0),
            warnings=warnings,
            cwd=saved_cwd,
            generated_code=code or "",
            artifacts=_artifacts_from_run(run),
            reason="non_approvable_precheck",
        )

    needs = _approvable_needs(needs_full)
    caps = _needs_to_caps(needs)

    now_iso = _utc_now_iso()
    with db() as conn:
        granted = {cap: _has_grant_for_cap(conn, cap, now_iso) for cap in caps}
    missing = [cap for cap in caps if not granted.get(cap, False)]

    if missing:
        return AgentRunResponse(
            run_id=run_id,
            status=STATUS_NEEDS,
            attempt=int(run.get("attempt") or 0),
            cwd=saved_cwd,
            warnings=warnings,
            needs_approval=needs,
            missing_capabilities=_expand_missing_caps_for_compat(missing),
            blocked_reason="missing_approval",
            error="Pending approval required",
        )

    next_attempt = int(run.get("attempt") or 0) + 1
    approvals = _approvals_from_needs(needs)
    allow_imports = _allow_imports_from_approvals(approvals)

    row = {
        "run_id": run_id,
        "created_ts": _now(),
        "status": STATUS_RUNNING,
        "attempt": next_attempt,
        "cwd": saved_cwd,
        "prompt": prompt,
        "code": code,
        "warnings": json.dumps(warnings),
        "approvals": json.dumps(approvals),
        "stdout": "",
        "stderr": "",
        "error": "",
        "candidate": 1,
        "candidate_attempt": 1,
        "candidate_score": 0,
        "outcome_reason": "{}",
    }
    _validate_row_invariants(row)
    with db() as conn:
        _persist(conn, row)

    stdout, stderr, err = execute_python(STATE.agent_policy, run_id, code, allow_imports=allow_imports, cwd=saved_cwd or None)

    if err == "POLICY_VIOLATION":
        row["status"] = STATUS_BLOCKED
        row["stdout"] = stdout
        row["stderr"] = stderr
        row["error"] = "POLICY_VIOLATION"
        row["candidate_score"] = _score_candidate(row, warnings)
        row["outcome_reason"] = json.dumps(_outcome_reason(row, warnings), ensure_ascii=False)
        _validate_row_invariants(row)
        with db() as conn:
            _persist(conn, row)
        return policy_blocked_response(run_id=run_id, attempt=next_attempt, warnings=warnings, cwd=saved_cwd, stderr=stderr, stdout=stdout, generated_code=row.get("code") or "", artifacts=_artifacts_from_run(row), reason="sandbox_policy_violation")

    if _no_stdout(stdout) and not err:
        row["status"] = STATUS_FAILED
        row["stdout"] = stdout
        row["stderr"] = stderr
        row["error"] = "EMPTY_OUTPUT: code ran but produced no output"
        row["candidate_score"] = _score_candidate(row, warnings)
        row["outcome_reason"] = json.dumps(_outcome_reason(row, warnings), ensure_ascii=False)
        _validate_row_invariants(row)
        with db() as conn:
            _persist(conn, row)
        return AgentRunResponse(run_id=run_id, status=STATUS_FAILED, attempt=next_attempt, cwd=saved_cwd, warnings=warnings, stdout=stdout, stderr=stderr, error=row["error"], failed_reason="empty_output", generated_code=row.get("code") or "", artifacts=_artifacts_from_run(row))

    if (not err) and (stderr and stderr.strip()):
        row["status"] = STATUS_FAILED
        row["stdout"] = stdout
        row["stderr"] = stderr
        row["error"] = f"STDERR_OUTPUT: {stderr.strip()}"
        row["candidate_score"] = _score_candidate(row, warnings)
        row["outcome_reason"] = json.dumps(_outcome_reason(row, warnings), ensure_ascii=False)
        _validate_row_invariants(row)
        with db() as conn:
            _persist(conn, row)
        return AgentRunResponse(run_id=run_id, status=STATUS_FAILED, attempt=next_attempt, cwd=saved_cwd, warnings=warnings, stdout=stdout, stderr=stderr, error=row["error"], failed_reason="stderr", generated_code=row.get("code") or "", artifacts=_artifacts_from_run(row))

    if err:
        row["status"] = STATUS_FAILED
        row["stdout"] = stdout
        row["stderr"] = stderr
        row["error"] = (err or "").strip() or "UNKNOWN_ERROR"
        row["candidate_score"] = _score_candidate(row, warnings)
        row["outcome_reason"] = json.dumps(_outcome_reason(row, warnings), ensure_ascii=False)
        _validate_row_invariants(row)
        with db() as conn:
            _persist(conn, row)
        return AgentRunResponse(run_id=run_id, status=STATUS_FAILED, attempt=next_attempt, cwd=saved_cwd, warnings=warnings, stdout=stdout, stderr=stderr, error=row["error"], failed_reason="exception", generated_code=row.get("code") or "", artifacts=_artifacts_from_run(row))

    row["status"] = STATUS_SUCCESS
    row["stdout"] = stdout
    row["stderr"] = stderr
    row["error"] = ""
    row["candidate_score"] = _score_candidate(row, warnings)
    row["outcome_reason"] = json.dumps(_outcome_reason(row, warnings), ensure_ascii=False)

    _validate_row_invariants(row)
    with db() as conn:
        _persist(conn, row)

    try:
        _finalize_run(run_id, winner_row=row, all_rows=None)
    except Exception:
        pass

    return AgentRunResponse(run_id=run_id, status=STATUS_SUCCESS, attempt=next_attempt, cwd=saved_cwd, warnings=warnings, stdout=stdout, stderr=stderr, error="", artifacts=_artifacts_from_run(row))


@app.post("/agent/resume/{run_id}", response_model=AgentRunResponse)
def agent_resume(run_id: str, attempt: Optional[int] = Query(None)) -> AgentRunResponse:
    """
    CRITICAL FIX:
      - Build needs_row (and read cur.description) INSIDE the DB context.
      - Do not access cursor metadata after leaving the connection scope.
    """
    with db() as conn:
        ensure_db_schema(conn)
        if attempt is not None:
            cur = conn.execute(
                """
                SELECT *
                FROM agent_attempts
                WHERE run_id = ? AND attempt = ? AND status = ?
                ORDER BY candidate DESC, candidate_attempt DESC
                LIMIT 1
                """,
                (run_id, int(attempt), STATUS_NEEDS),
            )
        else:
            cur = conn.execute(
                """
                SELECT *
                FROM agent_attempts
                WHERE run_id = ? AND status = ?
                ORDER BY attempt DESC, candidate DESC, candidate_attempt DESC
                LIMIT 1
                """,
                (run_id, STATUS_NEEDS),
            )
        row = cur.fetchone()
        if row is None:
            return AgentRunResponse(run_id=run_id, status=STATUS_FAILED, error="No pending approvals", failed_reason="not_found")
        cols = [d[0] for d in cur.description]
        needs_row = dict(zip(cols, row))

        cur_max = conn.execute("SELECT COALESCE(MAX(attempt), 0) FROM agent_attempts WHERE run_id = ?", (run_id,))
        max_attempt = int((cur_max.fetchone() or [0])[0] or 0)

    attempt_no = int(needs_row.get("attempt") or 0)
    candidate = int(needs_row.get("candidate") or 1)
    candidate_attempt = int(needs_row.get("candidate_attempt") or 1)
    new_attempt = (max_attempt + 1) if max_attempt >= 0 else (attempt_no + 1)

    prompt = needs_row.get("prompt") or ""
    code = needs_row.get("code") or ""
    saved_cwd = (needs_row.get("cwd") or "").strip()

    warnings = risk_scan(code)
    needs_full = classify_warnings(warnings)

    if needs_full.get("policy_block"):
        blocked_row = {
            "run_id": run_id,
            "created_ts": _now(),
            "status": STATUS_BLOCKED,
            "attempt": new_attempt,
            "cwd": saved_cwd,
            "prompt": prompt,
            "code": code,
            "warnings": json.dumps(warnings),
            "approvals": json.dumps({}),
            "stdout": "",
            "stderr": "",
            "error": "POLICY_VIOLATION",
            "candidate": candidate,
            "candidate_attempt": candidate_attempt + 1,
            "candidate_score": 0,
            "outcome_reason": "{}",
        }
        _validate_row_invariants(blocked_row)
        with db() as conn:
            _persist_attempt_only(conn, blocked_row)

        try:
            _finalize_run(run_id, winner_row=blocked_row, all_rows=None)
        except Exception:
            pass

        return policy_blocked_response(run_id=run_id, attempt=new_attempt, warnings=warnings, cwd=saved_cwd, generated_code=code or "", artifacts=_artifacts_from_run(blocked_row), reason="non_approvable_precheck")

    needs = _approvable_needs(needs_full)
    caps = _needs_to_caps(needs)

    now_iso = _utc_now_iso()
    with db() as conn:
        granted = {cap: _has_grant_for_cap(conn, cap, now_iso) for cap in caps}
    missing = [cap for cap in caps if not granted.get(cap, False)]

    if missing:
        return AgentRunResponse(
            run_id=run_id,
            status=STATUS_NEEDS,
            attempt=attempt_no,
            cwd=saved_cwd,
            warnings=warnings,
            needs_approval=needs,
            missing_capabilities=missing,
            blocked_reason="missing_approval",
            error="Pending approval required",
        )

    approvals = _approvals_from_needs(needs)
    if not policy_allows(STATE.agent_policy, needs, approvals):
        deny_row = {
            "run_id": run_id,
            "created_ts": _now(),
            "status": STATUS_NEEDS,
            "attempt": new_attempt,
            "cwd": saved_cwd,
            "prompt": prompt,
            "code": code,
            "warnings": json.dumps(warnings),
            "approvals": json.dumps(approvals),
            "stdout": "",
            "stderr": "",
            "error": "Core policy denies requested capabilities",
            "candidate": candidate,
            "candidate_attempt": candidate_attempt + 1,
            "candidate_score": 0,
            "outcome_reason": "{}",
        }
        _validate_row_invariants(deny_row)
        with db() as conn:
            _persist_attempt_only(conn, deny_row)

        return AgentRunResponse(
            run_id=run_id,
            status=STATUS_NEEDS,
            attempt=new_attempt,
            cwd=saved_cwd,
            warnings=warnings,
            needs_approval=needs,
            missing_capabilities=[],
            blocked_reason="missing_approval",
            error="Core policy denies requested capabilities",
        )

    allow_imports = _allow_imports_from_approvals(approvals)

    run_row = {
        "run_id": run_id,
        "created_ts": _now(),
        "status": STATUS_RUNNING,
        "attempt": new_attempt,
        "cwd": saved_cwd,
        "prompt": prompt,
        "code": code,
        "warnings": json.dumps(warnings),
        "approvals": json.dumps(approvals),
        "stdout": "",
        "stderr": "",
        "error": "",
        "candidate": candidate,
        "candidate_attempt": candidate_attempt + 1,
        "candidate_score": 0,
        "outcome_reason": "{}",
    }
    _validate_row_invariants(run_row)
    with db() as conn:
        _persist_attempt_only(conn, run_row)

    stdout, stderr, err = execute_python(
        STATE.agent_policy,
        run_id,
        code,
        allow_imports=allow_imports,
        cwd=saved_cwd or None,
    )

    if err == "POLICY_VIOLATION":
        run_row["status"] = STATUS_BLOCKED
        run_row["stdout"] = stdout
        run_row["stderr"] = stderr
        run_row["error"] = "POLICY_VIOLATION"
    elif _no_stdout(stdout) and not err:
        run_row["status"] = STATUS_FAILED
        run_row["stdout"] = stdout
        run_row["stderr"] = stderr
        run_row["error"] = "EMPTY_OUTPUT: code ran but produced no output. You MUST print a visible result."
    elif (not err) and (stderr and stderr.strip()):
        run_row["status"] = STATUS_FAILED
        run_row["stdout"] = stdout
        run_row["stderr"] = stderr
        run_row["error"] = f"STDERR_OUTPUT: {stderr.strip()}"
    elif err:
        run_row["status"] = STATUS_FAILED
        run_row["stdout"] = stdout
        run_row["stderr"] = stderr
        run_row["error"] = (err or "").strip() or "UNKNOWN_ERROR"
    else:
        run_row["status"] = STATUS_SUCCESS
        run_row["stdout"] = stdout
        run_row["stderr"] = stderr
        run_row["error"] = ""

    run_row["candidate_score"] = _score_candidate(run_row, warnings)
    run_row["outcome_reason"] = json.dumps(_outcome_reason(run_row, warnings), ensure_ascii=False)

    _validate_row_invariants(run_row)
    with db() as conn:
        _persist_attempt_only(conn, run_row)

    try:
        _finalize_run(run_id, winner_row=run_row, all_rows=None)
    except Exception:
        pass

    if run_row["status"] == STATUS_SUCCESS:
        return AgentRunResponse(run_id=run_id, status=STATUS_SUCCESS, attempt=new_attempt, cwd=saved_cwd, warnings=warnings, stdout=stdout, stderr=stderr, error="", artifacts=_artifacts_from_run(run_row))

    if run_row["status"] == STATUS_BLOCKED:
        return policy_blocked_response(run_id=run_id, attempt=new_attempt, warnings=warnings, cwd=saved_cwd, stderr=stderr, stdout=stdout, generated_code=run_row.get("code") or "", artifacts=_artifacts_from_run(run_row), reason="sandbox_policy_violation")

    return AgentRunResponse(run_id=run_id, status=STATUS_FAILED, attempt=new_attempt, cwd=saved_cwd, warnings=warnings, stdout=stdout, stderr=stderr, error=run_row["error"], failed_reason="exception", generated_code=run_row.get("code") or "", artifacts=_artifacts_from_run(run_row))


@app.post("/agent/run", response_model=AgentRunResponse)
def agent_run(req: AgentRunRequest, idempotency_key: Optional[str] = Header(default=None, alias="Idempotency-Key")):
    if idempotency_key is not None and str(idempotency_key).strip():
        req.idempotency_key = str(idempotency_key).strip()
    else:
        req.idempotency_key = (req.idempotency_key or "").strip() or None
    req_cwd = (req.cwd or "").strip()
    created = _now()

    rewritten = None
    original_prompt = ""
    try:
        _ensure_state_initialized()
        rewritten, original_prompt = rewrite_prompt_if_enabled(
            prompt=req.prompt,
            api_key=str(getattr(STATE.settings, "gemini_api_key", "") or "").strip(),
            model=str(getattr(STATE.settings, "gemini_model", "") or "gemini-2.5-flash").strip(),
        )
    except Exception:
        rewritten = None
        original_prompt = ""

    if rewritten and str(rewritten).strip():
        req.prompt = str(rewritten).strip()

    with db() as conn:
        ensure_db_schema(conn)
        _ensure_job_queue_table(conn)

        # Backpressure guardrails
        try:
            max_q = int(os.getenv("SPARK_MAX_QUEUE_DEPTH", "0") or 0)
        except Exception:
            max_q = 0
        try:
            max_running = int(os.getenv("SPARK_MAX_RUNNING_JOBS", "0") or 0)
        except Exception:
            max_running = 0
        try:
            reject_status = int(os.getenv("SPARK_QUEUE_REJECT_HTTP_STATUS", "429") or 429)
        except Exception:
            reject_status = 429

        queued_n = None
        running_n = None
        try:
            rowq = conn.execute("SELECT COUNT(*) FROM job_queue WHERE status='queued'").fetchone()
            queued_n = int((rowq[0] if rowq else 0) or 0)
        except Exception:
            queued_n = None

        try:
            rowr = conn.execute("SELECT COUNT(*) FROM job_queue WHERE status='running'").fetchone()
            running_n = int((rowr[0] if rowr else 0) or 0)
        except Exception:
            running_n = None

        if max_q > 0 and queued_n is not None and queued_n >= max_q:
            raise HTTPException(
                status_code=reject_status,
                detail={"ok": False, "error": "queue_overloaded", "queued": queued_n, "max": max_q},
            )

        if max_running > 0 and running_n is not None and running_n >= max_running:
            # Recommended behavior: do NOT reject enqueue by default.
            try:
                log_jsonl(
                    "logs/audit.jsonl",
                    {
                        "type": "queue.running_at_capacity",
                        "running": running_n,
                        "max": max_running,
                    },
                )
            except Exception:
                pass

        if req.idempotency_key:
            row = conn.execute(
                "SELECT run_id FROM job_queue WHERE idempotency_key = ? LIMIT 1",
                (req.idempotency_key,),
            ).fetchone()
            if row:
                existing_run_id = str(row[0] or "").strip()
                existing = get_run(conn, existing_run_id) or {}
                existing_status = (existing.get("status") or "").strip() or STATUS_QUEUED
                try:
                    existing_warnings = json.loads(existing.get("warnings") or "[]")
                    if not isinstance(existing_warnings, list):
                        existing_warnings = []
                except Exception:
                    existing_warnings = []
                return AgentRunResponse(
                    run_id=existing_run_id,
                    status=existing_status,
                    attempt=int(existing.get("attempt") or 0),
                    cwd=str(existing.get("cwd") or ""),
                    warnings=existing_warnings,
                    stdout=str(existing.get("stdout") or ""),
                    stderr=str(existing.get("stderr") or ""),
                    error=str(existing.get("error") or ""),
                )

        run_id = uuid.uuid4().hex[:12]
        job_id = uuid.uuid4().hex

        run_snap = {
            "run_id": run_id,
            "created_ts": created,
            "status": STATUS_QUEUED,
            "attempt": 0,
            "cwd": req_cwd,
            "prompt": req.prompt,
            "code": "",
            "warnings": "[]",
            "approvals": "{}",
            "stdout": "",
            "stderr": "",
            "error": "",
        }
        _save_run(conn, run_snap)

        payload = {
            "prompt": req.prompt,
            "original_prompt": original_prompt,
            "cwd": req_cwd or None,
            "candidates": int(req.candidates or 1),
            "idempotency_key": req.idempotency_key,
        }

        try:
            conn.execute(
                """
                INSERT INTO job_queue
                  (job_id, run_id, status, idempotency_key, payload_json, created_ts)
                VALUES
                  (?, ?, 'queued', ?, ?, ?)
                """,
                (job_id, run_id, req.idempotency_key, json.dumps(payload), created),
            )
        except Exception:
            if req.idempotency_key:
                row2 = conn.execute(
                    "SELECT run_id FROM job_queue WHERE idempotency_key = ? LIMIT 1",
                    (req.idempotency_key,),
                ).fetchone()
                if row2:
                    existing_run_id = str(row2[0] or "").strip()
                    existing = get_run(conn, existing_run_id) or {}
                    existing_status = (existing.get("status") or "").strip() or STATUS_QUEUED
                    try:
                        existing_warnings = json.loads(existing.get("warnings") or "[]")
                        if not isinstance(existing_warnings, list):
                            existing_warnings = []
                    except Exception:
                        existing_warnings = []
                    conn.commit()
                    return AgentRunResponse(
                        run_id=existing_run_id,
                        status=existing_status,
                        attempt=int(existing.get("attempt") or 0),
                        cwd=str(existing.get("cwd") or ""),
                        warnings=existing_warnings,
                        stdout=str(existing.get("stdout") or ""),
                        stderr=str(existing.get("stderr") or ""),
                        error=str(existing.get("error") or ""),
                    )
            raise
        conn.commit()

    log_jsonl(
        "logs/audit.jsonl",
        {
            "type": "agent.run.enqueued",
            "run_id": run_id,
            "job_id": job_id,
            "idempotency_key": req.idempotency_key or "",
            "candidates": int(req.candidates or 1),
        },
    )
    return AgentRunResponse(run_id=run_id, status=STATUS_QUEUED)
