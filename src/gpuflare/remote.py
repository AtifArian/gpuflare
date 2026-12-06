"""Code that runs INSIDE Modal containers. Stdlib only at import time."""
import os
import re
import subprocess
from pathlib import Path

ROOT = "/vol"


def _commit():
    import modal
    modal.Volume.from_name(os.environ["GPUFLARE_VOLUME"]).commit()


def _reload():
    import modal
    modal.Volume.from_name(os.environ["GPUFLARE_VOLUME"]).reload()


def _missing_runs(frames_dir: Path, start: int, end: int):
    have = {int(m.group(1)) for f in frames_dir.glob("frame_*.png") if (m := re.match(r"frame_(\d+)\.png", f.name))}
    runs, cur = [], None
    for n in range(start, end + 1):
        if n in have:
            cur = None
        elif cur is None:
            cur = [n, n]; runs.append(cur)
        else:
            cur[1] = n
    return runs


def render_chunk(job: str, blend: str, start: int, end: int, device: str) -> str:
    _reload()
    out = Path(ROOT, job, "frames")
    out.mkdir(parents=True, exist_ok=True)
    try:
        # a retried container skips frames that already exist
        for s, e in _missing_runs(out, start, end):
            subprocess.run(["/opt/blender/blender", "-b", f"{ROOT}/{job}/in/{blend}",
                            "-o", f"{out}/frame_####", "-F", "PNG",
                            "-s", str(s), "-e", str(e), "-a", "--", "--cycles-device", device], check=True)
    finally:
        _commit()
    return f"frames {start}-{end} done"


def run_script(job: str, entry: str) -> str:
    _reload()
    base = Path(ROOT, job)
    for d in ("data", "results", "ckpt"):
        (base / d).mkdir(parents=True, exist_ok=True)
        if not os.path.lexists(f"/{d}"):
            os.symlink(base / d, f"/{d}")   # user scripts use /data, /results, /ckpt
    try:
        subprocess.run(["python", "-u", str(base / "in" / entry)], check=True, cwd=base / "in")
    finally:
        _commit()
    return "script finished"
