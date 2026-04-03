from __future__ import annotations

import hashlib
import os
import re
from dataclasses import dataclass
from typing import Optional


@dataclass(frozen=True)
class ActiveWindowInfo:
    process_name: str
    title_hash: str
    title_redacted: Optional[str] = None


def _sha256(text: str) -> str:
    return hashlib.sha256((text or "").encode("utf-8", errors="ignore")).hexdigest()


_PATH_RE = re.compile(r"([A-Za-z]:\\[^\s]+|/[^\s]+)")
_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_LONG_NUM_RE = re.compile(r"\b\d{6,}\b")


def _redact_title(title: str) -> str:
    t = title or ""
    t = _PATH_RE.sub("<path>", t)
    t = _EMAIL_RE.sub("<email>", t)
    t = _LONG_NUM_RE.sub("<num>", t)
    # optionally trim after common delimiters
    for delim in (" | ", " - "):
        if delim in t:
            t = t.split(delim, 1)[0]
    return t.strip()[:120]


def get_active_window_process_and_title() -> ActiveWindowInfo:
    """Best-effort Windows active window collector.

    Safe defaults:
    - Always returns process_name (or 'unknown')
    - Always returns title_hash
    - Returns title_redacted only if OBSERVER_ALLOW_TITLES=1

    Implementation uses ctypes + Win32 APIs to get:
    - foreground window handle
    - process id
    - process image name
    - window title
    """

    allow_titles = (os.getenv("OBSERVER_ALLOW_TITLES", "0") or "0").strip() in {"1", "true", "yes", "on"}

    try:
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.WinDLL("user32", use_last_error=True)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        psapi = ctypes.WinDLL("psapi", use_last_error=True)

        GetForegroundWindow = user32.GetForegroundWindow
        GetWindowTextLengthW = user32.GetWindowTextLengthW
        GetWindowTextW = user32.GetWindowTextW
        GetWindowThreadProcessId = user32.GetWindowThreadProcessId

        OpenProcess = kernel32.OpenProcess
        CloseHandle = kernel32.CloseHandle
        GetProcessImageFileNameW = psapi.GetProcessImageFileNameW

        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000

        hwnd = GetForegroundWindow()
        if not hwnd:
            return ActiveWindowInfo(process_name="unknown", title_hash=_sha256(""), title_redacted=None)

        # window title
        length = int(GetWindowTextLengthW(hwnd) or 0)
        buf = ctypes.create_unicode_buffer(length + 1)
        GetWindowTextW(hwnd, buf, length + 1)
        title = buf.value or ""

        # pid
        pid = wintypes.DWORD()
        GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        pid_i = int(pid.value or 0)

        process_name = "unknown"
        if pid_i:
            hproc = OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid_i)
            if hproc:
                try:
                    pbuf = ctypes.create_unicode_buffer(260)
                    n = int(GetProcessImageFileNameW(hproc, pbuf, 260) or 0)
                    full = (pbuf.value or "")[:n] if n else (pbuf.value or "")
                    # full is typically like \Device\HarddiskVolume...\Code.exe
                    process_name = (full.split("\\")[-1] if full else "unknown") or "unknown"
                finally:
                    try:
                        CloseHandle(hproc)
                    except Exception:
                        pass

        th = _sha256(title)
        tr = _redact_title(title) if allow_titles else None
        return ActiveWindowInfo(process_name=process_name, title_hash=th, title_redacted=tr)

    except Exception:
        return ActiveWindowInfo(process_name="unknown", title_hash=_sha256(""), title_redacted=None)
