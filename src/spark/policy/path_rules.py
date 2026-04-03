from __future__ import annotations
import os

BLOCKED_PREFIXES_WIN = [
    r"C:\Windows",
    r"C:\Program Files",
    r"C:\Program Files (x86)",
    r"C:\ProgramData",
]

def _norm(p: str) -> str:
    # Normalize for Windows-like comparisons even if run elsewhere
    p = p.replace("/", "\")
    return os.path.normpath(p)

def is_system_path(path: str) -> bool:
    p = _norm(path)
    for pref in BLOCKED_PREFIXES_WIN:
        if p.lower().startswith(_norm(pref).lower()):
            return True
    return False

def is_within_workspace(path: str, workspace_dir: str) -> bool:
    # workspace_dir is relative or absolute; compare absolute normalized
    wd = os.path.abspath(workspace_dir)
    p = os.path.abspath(path)
    # Ensure separator boundary
    wd = os.path.normpath(wd)
    p = os.path.normpath(p)
    return p.lower().startswith((wd + os.sep).lower()) or p.lower() == wd.lower()
