from __future__ import annotations

import builtins
import json
import os
import sys
import types
from pathlib import Path

BLOCK_IMPORTS = {"os", "subprocess", "shutil", "ctypes", "winreg", "socket", "sys"}
VIOL = "SPARK_POLICY_VIOLATION"

# Env keys we will remove inside the sandbox to prevent accidental leakage
# (Parent should still NOT pass them; this is defense-in-depth.)
SECRET_ENV_KEYS = {
    "GEMINI_API_KEY",
    "GOOGLE_API_KEY",
    "OPENAI_API_KEY",
    "ANTHROPIC_API_KEY",
    "AZURE_OPENAI_API_KEY",
    "DEEPSEEK_API_KEY",
    "COHERE_API_KEY",
}


def _real(p: str) -> str:
    # Stable absolute, normalized path
    return str(Path(p).expanduser().resolve())


def _is_within(base_dir: str, target: str) -> bool:
    """
    Robust containment check:
    - both sides resolved
    - treat base itself as allowed
    """
    base = Path(base_dir).resolve()
    t = Path(target).resolve()
    try:
        t.relative_to(base)
        return True
    except ValueError:
        return False


def _guard_path(workspace: str, p: str, what: str) -> str:
    """
    Returns a normalized absolute path after enforcing workspace containment.

    IMPORTANT:
      - Resolve relative paths against CURRENT working directory (os.getcwd()).
        This makes sandbox 'cwd' work correctly.
      - Still enforces that the final resolved path stays within workspace.
    """
    # Resolve relative paths against current sandbox cwd
    if not os.path.isabs(p):
        p = os.path.join(os.getcwd(), p)

    p_abs = _real(p)

    if not _is_within(workspace, p_abs):
        sys.stderr.write(f"{VIOL}: {what} outside workspace -> {p_abs}\n")
        raise PermissionError(f"{VIOL}: {what} outside workspace -> {p_abs}")

    return p_abs


def _wrap_os(workspace: str, os_mod):
    wrapped = types.SimpleNamespace(**os_mod.__dict__)

    def listdir(path="."):
        safe_abs = _guard_path(workspace, str(path), "os.listdir")
        return os_mod.listdir(safe_abs)

    def scandir(path="."):
        safe_abs = _guard_path(workspace, str(path), "os.scandir")
        return os_mod.scandir(safe_abs)

    def makedirs(name, mode=0o777, exist_ok=False):
        safe_abs = _guard_path(workspace, str(name), "os.makedirs")
        return os_mod.makedirs(safe_abs, mode=mode, exist_ok=exist_ok)

    def remove(path):
        safe_abs = _guard_path(workspace, str(path), "os.remove")
        return os_mod.remove(safe_abs)

    def unlink(path):
        safe_abs = _guard_path(workspace, str(path), "os.unlink")
        return os_mod.unlink(safe_abs)

    def rmdir(path):
        safe_abs = _guard_path(workspace, str(path), "os.rmdir")
        return os_mod.rmdir(safe_abs)

    def rename(src, dst):
        safe_src = _guard_path(workspace, str(src), "os.rename(src)")
        safe_dst = _guard_path(workspace, str(dst), "os.rename(dst)")
        return os_mod.rename(safe_src, safe_dst)

    def replace(src, dst):
        safe_src = _guard_path(workspace, str(src), "os.replace(src)")
        safe_dst = _guard_path(workspace, str(dst), "os.replace(dst)")
        return os_mod.replace(safe_src, safe_dst)

    wrapped.listdir = listdir
    wrapped.scandir = scandir
    wrapped.makedirs = makedirs
    wrapped.remove = remove
    wrapped.unlink = unlink
    wrapped.rmdir = rmdir
    wrapped.rename = rename
    wrapped.replace = replace
    return wrapped


def _wrap_shutil(workspace: str, shutil_mod):
    wrapped = types.SimpleNamespace(**shutil_mod.__dict__)

    def rmtree(path, *args, **kwargs):
        safe_abs = _guard_path(workspace, str(path), "shutil.rmtree")
        return shutil_mod.rmtree(safe_abs, *args, **kwargs)

    def move(src, dst, *args, **kwargs):
        safe_src = _guard_path(workspace, str(src), "shutil.move(src)")
        safe_dst = _guard_path(workspace, str(dst), "shutil.move(dst)")
        return shutil_mod.move(safe_src, safe_dst, *args, **kwargs)

    def copy(src, dst, *args, **kwargs):
        safe_src = _guard_path(workspace, str(src), "shutil.copy(src)")
        safe_dst = _guard_path(workspace, str(dst), "shutil.copy(dst)")
        return shutil_mod.copy(safe_src, safe_dst, *args, **kwargs)

    def copy2(src, dst, *args, **kwargs):
        safe_src = _guard_path(workspace, str(src), "shutil.copy2(src)")
        safe_dst = _guard_path(workspace, str(dst), "shutil.copy2(dst)")
        return shutil_mod.copy2(safe_src, safe_dst, *args, **kwargs)

    wrapped.rmtree = rmtree
    wrapped.move = move
    wrapped.copy = copy
    wrapped.copy2 = copy2
    return wrapped


def _wrap_pathlib(workspace: str):
    orig = Path

    class SafePath(orig):
        def _guard_self(self, what: str):
            _guard_path(workspace, str(self), what)

        def iterdir(self):
            self._guard_self("pathlib.Path.iterdir")
            return super().iterdir()

        def glob(self, pattern):
            self._guard_self("pathlib.Path.glob")
            return super().glob(pattern)

        def rglob(self, pattern):
            self._guard_self("pathlib.Path.rglob")
            return super().rglob(pattern)

        def read_text(self, *args, **kwargs):
            self._guard_self("pathlib.Path.read_text")
            return super().read_text(*args, **kwargs)

        def write_text(self, data, *args, **kwargs):
            self._guard_self("pathlib.Path.write_text")
            return super().write_text(data, *args, **kwargs)

        def unlink(self, *args, **kwargs):
            self._guard_self("pathlib.Path.unlink")
            return super().unlink(*args, **kwargs)

        def rmdir(self):
            self._guard_self("pathlib.Path.rmdir")
            return super().rmdir()

        def mkdir(self, *args, **kwargs):
            self._guard_self("pathlib.Path.mkdir")
            return super().mkdir(*args, **kwargs)

        def rename(self, target):
            self._guard_self("pathlib.Path.rename(src)")
            _guard_path(workspace, str(target), "pathlib.Path.rename(dst)")
            return super().rename(target)

        def replace(self, target):
            self._guard_self("pathlib.Path.replace(src)")
            _guard_path(workspace, str(target), "pathlib.Path.replace(dst)")
            return super().replace(target)

    return SafePath


def _scrub_env() -> None:
    for k in list(os.environ.keys()):
        if k.upper() in SECRET_ENV_KEYS:
            os.environ.pop(k, None)


def _tripwire_env_leak() -> None:
    leaked = [k for k in SECRET_ENV_KEYS if os.getenv(k)]
    if leaked:
        sys.stderr.write(f"{VIOL}: secret env var(s) present -> {','.join(leaked)}\n")
        raise PermissionError(f"{VIOL}: secret env var(s) present -> {','.join(leaked)}")


def run(payload_path: str, policy_path: str) -> None:
    payload_abs = _real(payload_path)
    policy_abs = _real(policy_path)

    with open(policy_abs, "r", encoding="utf-8") as f:
        policy = json.load(f)

    workspace = _real(policy["workspace_dir"])
    allow_imports = set(policy.get("allow_imports", []))

    # Force sandbox working directory to workspace
    os.chdir(workspace)

    # Optional: chdir into guarded subdir (relative)
    cwd = (policy.get("cwd") or "").strip()
    if cwd:
        safe_cwd_abs = _guard_path(workspace, cwd, "cwd")
        os.chdir(safe_cwd_abs)

    # Env leak defense
    _scrub_env()
    _tripwire_env_leak()

    # --- open() guard ---
    _orig_open = builtins.open

    def safe_open(file, mode="r", *args, **kwargs):
        file_str = str(file)

        # Allow the runner itself to read its own payload + policy files.
        file_abs = _real(file_str) if os.path.isabs(file_str) else _real(os.path.join(os.getcwd(), file_str))
        if file_abs == payload_abs or file_abs == policy_abs:
            return _orig_open(file_abs, mode, *args, **kwargs)

        safe_abs2 = _guard_path(workspace, file_str, "open()")
        return _orig_open(safe_abs2, mode, *args, **kwargs)

    builtins.open = safe_open

    # --- import guard + module wrapping ---
    _orig_import = builtins.__import__
    safe_os = None
    safe_shutil = None
    SafePath = _wrap_pathlib(workspace)

    def guarded_import(name, globals=None, locals=None, fromlist=(), level=0):
        nonlocal safe_os, safe_shutil
        top = name.split(".")[0]

        if top in BLOCK_IMPORTS and top not in allow_imports:
            sys.stderr.write(f"{VIOL}: import {top}\n")
            raise PermissionError(f"{VIOL}: import {top}")

        mod = _orig_import(name, globals, locals, fromlist, level)

        if top == "os" and top in allow_imports:
            if safe_os is None:
                safe_os = _wrap_os(workspace, mod)
            return safe_os

        if top == "shutil" and top in allow_imports:
            if safe_shutil is None:
                safe_shutil = _wrap_shutil(workspace, mod)
            return safe_shutil

        if top == "pathlib" and top in allow_imports:
            m = types.SimpleNamespace(**mod.__dict__)
            m.Path = SafePath
            return m

        return mod

    builtins.__import__ = guarded_import

    # Execute payload
    code = _orig_open(payload_abs, "r", encoding="utf-8").read()
    try:
        compiled = compile(code, payload_abs, "exec")
    except SyntaxError as e:
        # Short, clear message so API/callers get a clean error instead of a long traceback
        msg = f"SyntaxError in payload (line {e.lineno or '?'}): {e.msg}"
        if e.text:
            msg += f"\n  {e.text.strip()}"
        sys.stderr.write(msg + "\n")
        sys.exit(1)
    exec(compiled, {"__name__": "__main__"})


if __name__ == "__main__":
    run(sys.argv[1], sys.argv[2])
