"""Pure planning helpers (no Modal import): prices, containers, spend cap."""
from __future__ import annotations

from pathlib import Path

from . import blend, chunks
from .job import Job

try:
    import tomllib
except ModuleNotFoundError:  # py3.10
    import tomli as tomllib

_PRICES = tomllib.loads((Path(__file__).parent / "prices.toml").read_text())
PRICES = _PRICES["gpu"]
PRICES_UPDATED = _PRICES.get("updated", "unknown")
RETRIES = 1
COST_INCLUDES = ["gpu"]  # CPU/memory are billed by Modal on top; we can't measure container usage


def rate(gpu: str) -> float:
    return PRICES.get(gpu, PRICES.get(gpu.split(":")[0], 0.0011))  # unknown GPU: assume H100-ish


def job_name(job: Job) -> str:
    return "".join(c if c.isalnum() or c in "-_" else "-" for c in Path(job.entry).stem)


def blender_url(job: Job) -> str:
    mm = blend.blend_version(job.entry)
    full = job.blender_build or f"{mm}.0"
    return f"https://download.blender.org/release/Blender{mm}/blender-{full}-linux-x64.tar.xz"


def frame_ranges(job: Job) -> list:
    """One (start, end) per Blender container; script mode always uses one container."""
    if job.mode == "blender":
        return chunks.split_frames(job.frame_start, job.frame_end, job.count, job.min_chunk)
    return [None]


def cap_seconds(job: Job, containers: int) -> int:
    """Per-container Modal timeout so total GPU spend stays near max_cost, even if this PC sleeps."""
    return max(60, min(86400, int(job.max_cost / (containers * rate(job.gpu)))))
