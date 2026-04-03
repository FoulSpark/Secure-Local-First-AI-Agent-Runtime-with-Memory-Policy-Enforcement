from __future__ import annotations
import ast
import re

RISKY_IMPORTS = {
    "os", "subprocess", "shutil", "pathlib", "ctypes", "sys", "socket",
    "requests", "urllib", "http", "winreg",
}

# Absolute Windows path like C:\...
WIN_ABS = re.compile(r"^[A-Za-z]:\\")
# Absolute POSIX path like /etc/...
POSIX_ABS = re.compile(r"^/")

RISKY_CALLS = {
    ("os", "remove"), ("os", "unlink"), ("os", "rmdir"), ("os", "system"),
    ("shutil", "rmtree"), ("shutil", "move"),
    ("subprocess", "run"), ("subprocess", "Popen"), ("subprocess", "call"),
}

# FS-ish calls where passing a path literal matters
FS_ARG_CALLS = {
    ("os", "listdir"), ("os", "scandir"), ("os", "makedirs"),
    ("os", "remove"), ("os", "unlink"), ("os", "rmdir"),
    ("shutil", "rmtree"), ("shutil", "move"), ("shutil", "copy"), ("shutil", "copy2"),
}

def _looks_abs_path(s: str) -> bool:
    s = s.strip()
    return bool(WIN_ABS.match(s) or POSIX_ABS.match(s))

def _iter_string_literals(tree: ast.AST):
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            yield node.value

def scan(code: str) -> list[str]:
    warnings: list[str] = []
    try:
        tree = ast.parse(code)
    except SyntaxError:
        return ["SyntaxError: cannot analyze risk"]

    # 1) Imports
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                top = a.name.split(".")[0]
                if top in RISKY_IMPORTS:
                    warnings.append(f"Imports risky module: {top}")
        elif isinstance(node, ast.ImportFrom) and node.module:
            top = node.module.split(".")[0]
            if top in RISKY_IMPORTS:
                warnings.append(f"Imports risky module: {top}")

    # 2) Risky calls + literal path checks ONLY when passed into FS calls
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue

        if isinstance(node.func, ast.Attribute) and isinstance(node.func.value, ast.Name):
            mod = node.func.value.id
            fn = node.func.attr

            if (mod, fn) in RISKY_CALLS:
                warnings.append(f"Calls risky API: {mod}.{fn}()")

            if (mod, fn) in FS_ARG_CALLS:
                for arg in node.args:
                    if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                        s = arg.value

                        if ".." in s:
                            warnings.append("Path traversal attempt: '..' is not allowed")
                        if s.strip().startswith("~"):
                            warnings.append("Home expansion '~' is not allowed")
                        if _looks_abs_path(s):
                            warnings.append("Absolute path usage detected (not allowed)")

    # 3) Global string literal fallback:
    # Keep ONLY traversal + home expansion as global blocks (avoid false positives).
    # IMPORTANT: Only flag in short, path-like strings.  Large multi-line HTML/CSS/JS
    # blobs embedded in Python code legitimately contain '..' (JavaScript spread
    # operator [...arr], CSS ellipsis, float values like '0..1', etc.) and must NOT
    # be treated as path traversal attempts.
    _PATH_LIKE_MAX_LEN = 300
    for s in _iter_string_literals(tree):
        # Skip multi-line strings or strings that are clearly not paths
        if "\n" in s or len(s) > _PATH_LIKE_MAX_LEN:
            continue
        if ".." in s:
            warnings.append("Path traversal attempt: '..' is not allowed")
        if s.strip().startswith("~"):
            warnings.append("Home expansion '~' is not allowed")
        # NOTE: do NOT flag absolute paths here to avoid false positives

    # Deduplicate while preserving order
    seen = set()
    out: list[str] = []
    for w in warnings:
        if w not in seen:
            seen.add(w)
            out.append(w)
    return out
