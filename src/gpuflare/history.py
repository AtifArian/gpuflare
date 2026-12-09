"""Measured speeds, so later estimates use real numbers. GPUFLARE_HOME/history.json (newest last)."""
from __future__ import annotations

import json
import os
import statistics
import threading
import time
from pathlib import Path

from . import state

_LOCK = threading.RLock()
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
        with _LOCK:
            return json.loads(_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []


def record(key: str, kind: str, gpu: str, **data) -> None:
    """kind: 'frame' (data: s_per_frame, startup_s) or 'script' (data: duration_s)."""
    with _LOCK:
        rows = (_all() + [{"key": key, "kind": kind, "gpu": gpu, "ts": time.time(), **data}])[-_MAX:]
        state.write_whole(_file(), json.dumps(rows))


def latest(key: str, kind: str) -> dict[str, dict]:
    """Best record per GPU for this scene/script: the newest, except that a finished render beats any test."""
    out: dict[str, dict] = {}
    for r in _all():
        if r.get("key") == key and r.get("kind") == kind:
            old = out.get(r["gpu"])
            if not old or r.get("source") == "render" or old.get("source") != "render":
                out[r["gpu"]] = r
    return out


def tested_key(entry: str | Path, before: float, within: float = 3600) -> str | None:
    """Key of the version of this file that was test rendered shortly before `before`, however it has changed since."""
    path = Path(entry).resolve().as_posix().lower() + "|"
    keys = [r["key"] for r in _all() if r.get("kind") == "frame" and r.get("source") != "render"
            and r.get("key", "").startswith(path) and 0 <= before - r.get("ts", 0) <= within]
    return keys[-1] if keys else None


def record_render(key: str, gpu: str, s_per_frame: float, startup_s: float) -> None:
    """What a finished render really took. If the scene was tested first, also note how far off the test was."""
    tests = [r for r in _all() if r.get("key") == key and r.get("kind") == "frame" and r.get("gpu") == gpu
             and r.get("source") != "render"]
    ratio = s_per_frame / tests[-1]["s_per_frame"] if tests and tests[-1].get("s_per_frame") else None
    record(key, "frame", gpu, s_per_frame=s_per_frame, startup_s=startup_s, source="render", ratio=ratio)


def correction() -> tuple[float, int] | None:
    """(factor, renders): how much longer real renders take than their tests predicted. Median of the last 10,
    one per scene and GPU. None until a tested scene has been rendered."""
    ratios = {(r["key"], r["gpu"]): r["ratio"] for r in _all() if r.get("ratio")}
    recent = list(ratios.values())[-10:]
    if not recent:
        return None
    return min(max(statistics.median(recent), 0.5), 3.0), len(recent)
