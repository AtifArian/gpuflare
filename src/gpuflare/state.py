"""Local run registry so status/logs/cancel/pull work after the CLI exits."""
import json
import time
from pathlib import Path

FILE = Path(".gpuflare") / "runs.json"


def _all() -> list[dict]:
    return json.loads(FILE.read_text()) if FILE.exists() else []


def add(app_name: str, call_ids: list[str], volume: str, gpu: str, count: int, **extra) -> dict:
    run = {"app": app_name, "calls": call_ids, "volume": volume, "gpu": gpu,
           "count": count, "started": time.time(), **extra}
    FILE.parent.mkdir(exist_ok=True)
    FILE.write_text(json.dumps(_all() + [run], indent=2))
    return run


def latest() -> dict | None:
    runs = _all()
    return runs[-1] if runs else None
