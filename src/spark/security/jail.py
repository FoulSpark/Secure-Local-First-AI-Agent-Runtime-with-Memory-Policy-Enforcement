from __future__ import annotations
import os

def realpath(p: str) -> str:
    return os.path.realpath(os.path.abspath(p))

def is_within(base_dir: str, target_path: str) -> bool:
    base = realpath(base_dir) + os.sep
    tgt = realpath(target_path)
    return tgt == base[:-1] or tgt.startswith(base)
