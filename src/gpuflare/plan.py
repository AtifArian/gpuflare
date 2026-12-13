"""Pure planning helpers (no Modal import): prices, containers, spend cap."""
from __future__ import annotations

import hashlib
import os
from pathlib import Path

from . import blend, chunks, state
from .job import Job

try:
    import tomllib
except ModuleNotFoundError:  # py3.10
    import tomli as tomllib

_PRICES = tomllib.loads((Path(__file__).parent / "prices.toml").read_text())
PRICES = _PRICES["gpu"]
PRICES_UPDATED = _PRICES.get("updated", "unknown")
VRAM_GB = _PRICES.get("vram_gb", {})
REL_SPEED = _PRICES.get("rel_speed", {})
RETRIES = 1
COST_INCLUDES = ["gpu"]  # CPU/memory are billed by Modal on top; we can't measure container usage


def rate(gpu: str) -> float:
    return PRICES.get(gpu, PRICES.get(gpu.split(":")[0], 0.0011))  # unknown GPU: assume H100-ish


def job_name(job: Job) -> str:
    """The job's folder on the volume, from the file name. It holds checkpoints and results, so a second project
    whose file has the same name (two train.ipynb) gets its own."""
    def where(entry) -> str:
        return os.path.normcase(os.path.abspath(entry))
    name = "".join(c if c.isalnum() or c in "-_" else "-" for c in Path(job.entry).stem)
    for r in reversed(state.list_runs()):            # oldest first
        entry = (r.get("spec") or {}).get("entry")
        if r.get("job") == name and entry:           # the first one to use a name keeps it
            return name if where(entry) == where(job.entry) else f"{name}-{hashlib.sha1(where(job.entry).encode()).hexdigest()[:6]}"
    return name


def blender_url(job: Job) -> str:
    mm = blend.blend_version(job.entry)
    full = job.blender_build or f"{mm}.0"
    return f"https://download.blender.org/release/Blender{mm}/blender-{full}-linux-x64.tar.xz"


def frame_ranges(job: Job) -> list:
    """One (start, end) per Blender container; script mode always uses one container."""
    if job.mode == "blender":
        return chunks.split_frames(job.frame_start, job.frame_end, job.count, job.min_chunk)
    return [None]


def estimate_from_timing(data: dict, spawned: float, gpu: str, target: dict) -> dict:
    """Turn the container's frame timings (sub-second, recorded inside the container) into an estimate.
    data = {entry, blender_start, frames: {"696": t, ...}}; spawned = when we launched it (local clock).
    Frame 1 of the test pays shader compile and cache warm-up, so only the gaps after it give steady speed."""
    times = sorted(data["frames"].values())
    if not times:
        return {"error": "the test render produced no frames"}
    first_done = times[0] - data["blender_start"]          # file load + shader compile + the first frame
    cold = max(data["entry"] - spawned, 0.0)                # container/image start, seen from this PC's clock
    if len(times) >= 2:
        s_per_frame = (times[-1] - times[0]) / (len(times) - 1)
        load = max(first_done - s_per_frame, 0.0)
        est = {"startup_s": cold + load, "s_per_frame": s_per_frame, "accurate": True,
               "breakdown": {"cold_start_s": cold, "load_and_compile_s": load}}   # startup varies run to run: show both
    else:                                                   # one frame: cannot separate startup from render
        est = {"startup_s": cold, "s_per_frame": first_done, "accurate": False,
               "breakdown": {"cold_start_s": cold, "load_and_compile_s": None}}
    est.update(gpu=gpu, frame=min(int(k) for k in data["frames"]), frames_timed=len(times))
    est["projected"] = project(est, target["frames"], target["containers"], target["gpu"])
    return est


def measure_render(frames: dict[str, float], start: int, end: int, containers: int, spawned: float,
                   startup_s: float) -> float | None:
    """Seconds per frame a finished render really averaged: the estimate formula run backwards, from the time the
    last frame reached the volume. None if this run didn't make every frame (gaps, or frames left by an earlier run)."""
    times = [frames.get(f"frame_{n:04d}.png") for n in range(start, end + 1)]
    if not times or any(not t or t < spawned - 5 for t in times):
        return None
    share = -(-len(times) // max(containers, 1))
    s_per_frame = (max(times) - spawned - startup_s) / share
    return s_per_frame if s_per_frame > 0 else None


def project(estimate: dict, frames: int, containers: int, gpu: str) -> dict:
    """Project a full Blender run from a test render: per container, startup once plus its share of frames."""
    per_container = estimate["startup_s"] + -(-frames // containers) * estimate["s_per_frame"]
    cost = containers * per_container * rate(gpu)
    return {"seconds_per_container": per_container, "cost_low": cost * 0.8, "cost_high": cost * 1.25,
            "frames": frames, "containers": containers}


def cap_seconds(job: Job, containers: int) -> int:
    """Per-container Modal timeout so total GPU spend stays near max_cost, even if this PC sleeps."""
    return max(60, min(86400, int(job.max_cost / (containers * rate(job.gpu)))))
