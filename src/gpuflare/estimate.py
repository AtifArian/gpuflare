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
            "minutes": None, "cost_low": None, "cost_high": None, "basis": None}


def blender_table(entry: str, frames: int, containers: int) -> dict:
    """A finished render of this scene is used as it is. A test render times only a few frames, so its figure is
    corrected by how far earlier tests were from their real renders."""
    hist = history.latest(history.scene_key(entry), "frame")
    rendered = lambda h: h.get("source") == "render"                                        # noqa: E731
    base = max(hist.values(), key=lambda r: (rendered(r), r["ts"])) if hist else None
    fix = history.correction()
    adjusted = None
    rows = []
    for name in _names():
        r = _row(name)
        own = name in hist
        h = hist.get(name) or base
        if h:
            factor = fix[0] if fix and not rendered(h) else 1.0
            scale = 1.0 if own else _speed(h["gpu"]) / _speed(name)
            what = "your finished render" if rendered(h) else "a test"
            note = f", adjusted ×{factor:.1f}" if factor != 1.0 else ""
            if factor != 1.0:
                adjusted = factor
            r.update(source="measured" if own else "scaled", s_per_frame=h["s_per_frame"] * scale * factor,
                     startup_s=h.get("startup_s", STARTUP_DEFAULT),
                     basis=(what if own else f"{what} on {h['gpu']}, scaled (rough)") + note)
            secs = r["startup_s"] + -(-frames // max(containers, 1)) * r["s_per_frame"]
            cost = max(containers, 1) * secs * plan.rate(name)
            if not own:
                spread = 0.35                          # another GPU: a guess, so say so with a wide range
            elif rendered(h):
                spread = 0.10
            else:
                spread = 0.15 if fix and fix[1] >= 3 else 0.25
            r.update(minutes=secs / 60, cost_low=cost * (1 - spread), cost_high=cost * (1 + spread))
        rows.append(r)
    return {"kind": "blender", "baseline": ({"gpu": base["gpu"], "source": "render" if rendered(base) else "test"} if base else None),
            "adjusted": adjusted, "rows": rows, "rank": _rank(rows), "prices_updated": plan.PRICES_UPDATED}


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
