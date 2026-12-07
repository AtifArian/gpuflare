"""Which files of a script's folder get uploaded alongside it. Simple .gitignore support (names, globs,
trailing-slash directories); negation lines (!x) are not supported."""
from __future__ import annotations

import fnmatch
import os
from pathlib import Path
from typing import Iterator

DEFAULT_EXCLUDES = {".git", "__pycache__", ".venv", "venv", "env", "node_modules", ".idea", ".vscode",
                    ".ipynb_checkpoints", ".mypy_cache", ".pytest_cache", ".DS_Store", ".gpuflare"}
MAX_BYTES = 500 * 1024 * 1024        # refuse above this: big data belongs in the data folder (uploaded once, hashed)
WARN_BYTES = 100 * 1024 * 1024


def _patterns(folder: Path) -> list[tuple[str, bool]]:
    out = []
    try:
        lines = (folder / ".gitignore").read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return out
    for ln in lines:
        ln = ln.strip()
        if not ln or ln.startswith(("#", "!")):
            continue
        out.append((ln.strip("/"), ln.endswith("/")))
    return out


def _ignored(rel: str, is_dir: bool, pats: list[tuple[str, bool]]) -> bool:
    parts = rel.split("/")
    if any(p in DEFAULT_EXCLUDES for p in parts) or (not is_dir and rel.endswith(".pyc")):
        return True
    for pat, dir_only in pats:
        if dir_only and not is_dir and not any(fnmatch.fnmatch(x, pat) for x in parts[:-1]):
            continue
        if fnmatch.fnmatch(rel, pat) or any(fnmatch.fnmatch(x, pat) for x in parts):
            return True
    return False


def iter_files(folder: str | Path) -> Iterator[Path]:
    """Yield paths relative to folder, skipping default excludes and .gitignore matches."""
    root = Path(folder)
    pats = _patterns(root)
    for dirpath, dirnames, filenames in os.walk(root):
        rel_dir = Path(dirpath).relative_to(root).as_posix()
        rel_dir = "" if rel_dir == "." else rel_dir
        dirnames[:] = [d for d in dirnames if not _ignored(f"{rel_dir}/{d}".lstrip("/"), True, pats)]
        for f in filenames:
            rel = f"{rel_dir}/{f}".lstrip("/")
            if not _ignored(rel, False, pats):
                yield Path(rel)


def summarize(folder: str | Path) -> dict:
    root = Path(folder)
    n = size = 0
    for rel in iter_files(root):
        try:
            size += (root / rel).stat().st_size
            n += 1
        except OSError:
            pass
    return {"files": n, "bytes": size}
