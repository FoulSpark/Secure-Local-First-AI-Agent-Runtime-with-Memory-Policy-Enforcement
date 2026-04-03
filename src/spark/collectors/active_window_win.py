from __future__ import annotations
import psutil

# Windows-only
import win32gui
import win32process

def get_active_window() -> tuple[str, str]:
    hwnd = win32gui.GetForegroundWindow()
    title = win32gui.GetWindowText(hwnd) or ""
    _, pid = win32process.GetWindowThreadProcessId(hwnd)
    try:
        proc = psutil.Process(pid)
        app = proc.name()
    except Exception:
        app = f"pid:{pid}"
    return app, title
