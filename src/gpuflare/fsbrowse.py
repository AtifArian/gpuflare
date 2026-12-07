"""List folders and files on this computer, for the UI's Browse dialog (the API only listens on 127.0.0.1)."""
from __future__ import annotations

import os
import string
import sys
from pathlib import Path

from .errors import GpuflareError

MAX_ENTRIES = 1500


def _drives() -> list[str]:
    if sys.platform != "win32":
        return ["/"]
    return [f"{c}:\\" for c in string.ascii_uppercase if os.path.exists(f"{c}:\\")]


def list_dir(path: str = "", exts: list[str] | None = None, dirs_only: bool = False) -> dict:
    """path "" = the home folder. exts: only show files with these suffixes (folders always shown)."""
    base = Path(path).expanduser() if path else Path.home()
    try:
        base = base.resolve()
        if not base.is_dir():
            base = base.parent
        entries = []
        for e in os.scandir(base):
            try:
                is_dir = e.is_dir()
                if dirs_only and not is_dir:
                    continue
                if not is_dir and exts and Path(e.name).suffix.lower() not in exts:
                    continue
                entries.append({"name": e.name, "dir": is_dir, "size": None if is_dir else e.stat().st_size})
            except OSError:
                continue                      # unreadable entry: skip it
    except OSError as e:
        raise GpuflareError("fs_unreadable", f"Cannot open {path or 'the folder'}: {e}") from e
    entries.sort(key=lambda x: (not x["dir"], x["name"].startswith("."), x["name"].lower()))
    parent = str(base.parent) if base.parent != base else None
    return {"path": str(base), "parent": parent, "home": str(Path.home()), "drives": _drives(),
            "entries": entries[:MAX_ENTRIES], "truncated": len(entries) > MAX_ENTRIES}
