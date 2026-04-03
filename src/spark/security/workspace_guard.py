# Content for sitecustomize.py - written at runtime into workspace/.spark_guard/
# This module is loaded by Python at startup when its dir is on PYTHONPATH.
# Enforces workspace-only file I/O (defense-in-depth with sandbox_runner).

SITECUSTOMIZE_TEMPLATE = '''# -*- coding: utf-8 -*-
"""Spark workspace guard - auto-loaded via sitecustomize. Enforces workspace-only file I/O."""
import os
import sys

_VIOL = "SPARK_POLICY_VIOLATION"
_ROOT = os.environ.get("SPARK_WORKSPACE_ROOT", "")

def _real(p):
    return os.path.normpath(os.path.abspath(os.path.expanduser(str(p))))

def _within_base(base, target):
    try:
        base = _real(base)
        t = _real(target)
        return os.path.commonpath([base, t]) == base
    except (ValueError, OSError):
        return False

def _guard(path, what):
    if not _ROOT:
        return path
    r = _real(path) if os.path.isabs(path) else _real(os.path.join(os.getcwd(), path))
    if not _within_base(_ROOT, r):
        sys.stderr.write(f"{_VIOL}: {what} outside workspace -> {r}\\n")
        raise PermissionError(f"{_VIOL}: {what} outside workspace -> {r}")
    return r

_orig_open = open

def _safe_open(file, mode="r", *a, **kw):
    path = os.path.abspath(os.path.expanduser(str(file)))
    _guard(path, "open")
    return _orig_open(file, mode, *a, **kw)

import builtins
builtins.open = _safe_open
'''
