"""App settings (theme, defaults, notifications...) stored in GPUFLARE_HOME/settings.json."""
from __future__ import annotations

import json
import os
from pathlib import Path

from .errors import GpuflareError

DEFAULTS: dict = {
    "theme": "system",            # system | light | dark
    "accent": "flare",            # flare | cobalt | violet | teal | graphite
    "compact": False,
    "text_scale": 1.0,
    "motion": True,
    "default_cap": 5.0,           # USD, pre-filled spend cap for new jobs
    "hold_over": 1.0,             # estimates above this (USD) need the hold-to-launch gesture
    "always_test": False,         # run a test render before every full render
    "priority": "balanced",       # cost | balanced | fast
    "output_folder": "",          # where results are downloaded; "" = ask / ./gpuflare-out
    "auto_download": True,        # with an output folder set: download results when a run finishes
    "open_on_finish": True,
    "notify": {"done": True, "fail": True, "cap80": True, "sound": False},
    "history_days": "90",         # "30" | "90" | "all": older runs are hidden from the list, never deleted
    "gpu_limit": 10,              # concurrent GPUs your Modal plan allows (Starter = 10)
    "warn_cloud_join": True,      # explain that joining on this computer is better before joining on Modal
    "nav_collapsed": False,       # main sidebar shrunk to icons
    "runs_list_hidden": False,    # recent-runs panel tucked away
    "onboarded": False,           # the first-run look-and-feel setup has been finished
}
_CHOICES = {"theme": ("system", "light", "dark"), "accent": ("flare", "cobalt", "violet", "teal", "graphite"),
            "priority": ("cost", "balanced", "fast"), "history_days": ("30", "90", "all")}
_RANGES = {"text_scale": (0.9, 1.2), "default_cap": (0.05, 10000.0), "hold_over": (0.0, 10000.0), "gpu_limit": (1, 1000)}


def _file() -> Path:
    return Path(os.environ.get("GPUFLARE_HOME", ".gpuflare")) / "settings.json"


def _merge(base: dict, patch: dict) -> dict:
    out = dict(base)
    for k, v in patch.items():
        if k not in DEFAULTS:
            raise GpuflareError("invalid_setting", f"Unknown setting {k!r}.")
        want = DEFAULTS[k]
        if isinstance(want, dict):
            if not isinstance(v, dict) or set(v) - set(want) or not all(isinstance(x, bool) for x in v.values()):
                raise GpuflareError("invalid_setting", f"{k} must be an object of true/false values {sorted(want)}.")
            out[k] = {**out[k], **v}
            continue
        if isinstance(want, bool):
            ok = isinstance(v, bool)
        elif isinstance(want, (int, float)):
            ok = isinstance(v, (int, float)) and not isinstance(v, bool)
            if ok and k in _RANGES and not _RANGES[k][0] <= v <= _RANGES[k][1]:
                raise GpuflareError("invalid_setting", f"{k} must be between {_RANGES[k][0]} and {_RANGES[k][1]}.")
            if ok and k == "gpu_limit":
                v = int(v)
        else:
            ok = isinstance(v, str)
        if not ok:
            raise GpuflareError("invalid_setting", f"{k} has the wrong type.")
        if k in _CHOICES and v not in _CHOICES[k]:
            raise GpuflareError("invalid_setting", f"{k} must be one of {list(_CHOICES[k])}.")
        out[k] = v
    return out


def load() -> dict:
    f = _file()
    try:
        saved = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
        return _merge(json.loads(json.dumps(DEFAULTS)), saved)
    except (ValueError, GpuflareError):      # a hand-edited or corrupt file must never break the app
        return json.loads(json.dumps(DEFAULTS))


def update(patch: dict) -> dict:
    merged = _merge(load(), patch)
    f = _file()
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(merged, indent=2), encoding="utf-8")
    os.replace(tmp, f)
    return merged


def reset() -> dict:
    _file().unlink(missing_ok=True)
    return load()
