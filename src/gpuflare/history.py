"""Measured speeds, so later estimates use real numbers. GPUFLARE_HOME/history.json (newest last)."""
from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path

_LOCK = threading.Lock()
_MAX = 500


def _file() -> Path:
    return Path(os.environ.get("GPUFLARE_HOME", ".gpuflare")) / "history.json"


def scene_key(entry: str | Path) -> str:
    """Identity of a scene/script: absolute path + size + mtime, so an edited file doesn't reuse old numbers."""
    p = Path(entry)
    try:
        st = p.stat()
        return f"{p.resolve().as_posix().lower()}|{st.st_size}|{int(st.st_mtime)}"
    except OSError:
        return f"{p.as_posix().lower()}|?|?"


def _all() -> list[dict]:
    try:
        return json.loads(_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []


def record(key: str, kind: str, gpu: str, **data) -> None:
    """kind: 'frame' (data: s_per_frame, startup_s) or 'script' (data: duration_s)."""
    with _LOCK:
        rows = (_all() + [{"key": key, "kind": kind, "gpu": gpu, "ts": time.time(), **data}])[-_MAX:]
        f = _file()
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps(rows), encoding="utf-8")


def latest(key: str, kind: str) -> dict[str, dict]:
    """Newest record per GPU for this scene/script."""
    out: dict[str, dict] = {}
    for r in _all():
        if r.get("key") == key and r.get("kind") == kind:
            out[r["gpu"]] = r
    return out
