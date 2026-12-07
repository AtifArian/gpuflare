"""GPU comparison table: price and memory always, time and cost only when there is a real measurement
(a test render or an earlier run of the same scene/script), scaled to other GPUs with the rough relative-speed table."""
from __future__ import annotations

from . import history, plan

STARTUP_DEFAULT = 90.0                      # seconds, used only if a measurement carries no startup figure
_SKIP = {"A100"}                            # alias of A100-40GB; one row is enough


def _names() -> list[str]:
    return [n for n in plan.PRICES if n not in _SKIP]


def _speed(gpu: str) -> float:
    return plan.REL_SPEED.get(gpu, 1.0)


def _rank(rows: list[dict]) -> dict:
    # Relative figures only, so ranking works before any measurement exists.
    by = lambda f: min(rows, key=f)["name"]                                    # noqa: E731
    return {"cost": by(lambda r: plan.rate(r["name"]) / _speed(r["name"])),
            "balanced": by(lambda r: plan.rate(r["name"]) / _speed(r["name"]) ** 2),
            "fast": by(lambda r: -_speed(r["name"]))}


def _row(name: str) -> dict:
    return {"name": name, "vram_gb": plan.VRAM_GB.get(name), "usd_per_hour": plan.rate(name) * 3600,
            "rel_speed": _speed(name), "source": None, "s_per_frame": None, "startup_s": None,
            "minutes": None, "cost_low": None, "cost_high": None}


def blender_table(entry: str, frames: int, containers: int) -> dict:
    hist = history.latest(history.scene_key(entry), "frame")
    base = max(hist.values(), key=lambda r: r["ts"]) if hist else None
    rows = []
    for name in _names():
        r = _row(name)
        h = hist.get(name)
        if h:
            r.update(source="measured", s_per_frame=h["s_per_frame"], startup_s=h.get("startup_s", STARTUP_DEFAULT))
        elif base:
            r.update(source="scaled", s_per_frame=base["s_per_frame"] * _speed(base["gpu"]) / _speed(name),
                     startup_s=base.get("startup_s", STARTUP_DEFAULT))
        if r["s_per_frame"] is not None:
            secs = r["startup_s"] + -(-frames // max(containers, 1)) * r["s_per_frame"]
            cost = max(containers, 1) * secs * plan.rate(name)
            spread = 0.10 if r["source"] == "measured" else 0.30      # a scaled figure is a guess: say so with a wider range
            r.update(minutes=secs / 60, cost_low=cost * (1 - spread), cost_high=cost * (1 + spread))
        rows.append(r)
    return {"kind": "blender", "baseline": ({"gpu": base["gpu"], "source": "test"} if base else None),
            "rows": rows, "rank": _rank(rows), "prices_updated": plan.PRICES_UPDATED}


def script_table(entry: str) -> dict:
    hist = history.latest(history.scene_key(entry), "script")
    base = max(hist.values(), key=lambda r: r["ts"]) if hist else None
    rows = []
    for name in _names():
        r = _row(name)
        h = hist.get(name)
        dur = None
        if h:
            r["source"], dur = "measured", h["duration_s"]
        elif base:
            r["source"], dur = "scaled", base["duration_s"] * _speed(base["gpu"]) / _speed(name)
        if dur is not None:
            spread = 0.10 if r["source"] == "measured" else 0.40
            r.update(minutes=dur / 60, cost_low=dur * plan.rate(name) * (1 - spread), cost_high=dur * plan.rate(name) * (1 + spread))
        rows.append(r)
    return {"kind": "script", "baseline": ({"gpu": base["gpu"], "source": "earlier run"} if base else None),
            "rows": rows, "rank": _rank(rows), "prices_updated": plan.PRICES_UPDATED}
