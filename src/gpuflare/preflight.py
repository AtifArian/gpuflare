"""Free pre-run checks: no upload, no Modal calls, no spend."""
from __future__ import annotations

import glob
import shutil
import subprocess
from pathlib import Path

from . import blend, notebook, plan
from .job import Job

_BPY_CHECK = (
    "import bpy\n"
    "for i in bpy.data.images:\n"
    "    if i.source in ('FILE','SEQUENCE','MOVIE') and not i.packed_file and i.filepath:\n"
    "        print('GF_UNPACKED:' + i.filepath)\n"
)


def check_script(entry: str | Path) -> str | None:
    """Return an error message if the .py/.ipynb cannot even compile, else None."""
    entry = Path(entry)
    try:
        src = notebook.ipynb_to_py(entry)[0] if entry.suffix == ".ipynb" else entry.read_text(encoding="utf-8")
    except (OSError, ValueError, KeyError) as e:
        return f"Cannot read {entry.name}: {e}"
    try:
        compile(src, entry.name, "exec")
    except SyntaxError as e:
        return f"Syntax error in {entry.name} line {e.lineno}: {e.msg}"
    return None


def find_blender() -> str | None:
    """Local Blender for the texture check: PATH first, then the standard Windows install folders."""
    found = shutil.which("blender")
    if found:
        return found
    for pattern in (r"C:\Program Files\Blender Foundation\Blender *\blender.exe",
                    "/Applications/Blender.app/Contents/MacOS/Blender"):
        hits = sorted(glob.glob(pattern))
        if hits:
            return hits[-1]
    return None


def unpacked_textures(blend_file: str | Path) -> list[str] | None:
    """External image files not packed into the .blend (they would be missing in the cloud).
    None means the check could not run (no local Blender, or it failed)."""
    exe = find_blender()
    if not exe:
        return None
    try:
        r = subprocess.run([exe, "-b", str(blend_file), "--python-expr", _BPY_CHECK],
                           capture_output=True, text=True, errors="replace", timeout=180)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if r.returncode != 0:
        return None
    return [ln.split("GF_UNPACKED:", 1)[1].strip() for ln in r.stdout.splitlines() if ln.startswith("GF_UNPACKED:")]


def preflight(job: Job) -> dict:
    errors: list[str] = []
    warnings: list[str] = []
    detected: dict = {}
    try:
        job.validate()
    except ValueError as e:
        errors.append(str(e))
    entry = Path(job.entry) if job.entry else None
    if entry and not entry.is_file():
        errors.append(f"File not found: {job.entry}")
    if job.data and not Path(job.data).is_dir():
        errors.append(f"Data folder not found: {job.data}")
    if job.requirements and not Path(job.requirements).is_file():
        errors.append(f"requirements file not found: {job.requirements}")
    if errors:
        return {"ok": False, "errors": errors, "warnings": warnings, "detected": detected}

    containers = len(plan.frame_ranges(job))
    cap = plan.cap_seconds(job, containers)
    detected.update(containers=containers, cap_seconds=cap, gpu_rate_per_s=plan.rate(job.gpu),
                    prices_updated=plan.PRICES_UPDATED)
    if cap < 600:
        warnings.append(f"Spend cap allows only {cap}s per container; a real run may be stopped early. Raise max_cost.")
    if containers > 10:
        warnings.append("Modal's Starter plan runs 10 GPUs at once; extra containers will queue.")

    if job.mode == "blender":
        try:
            detected["blender_version"] = blend.blend_version(entry)
            detected["blender_download"] = plan.blender_url(job)
        except ValueError as e:
            errors.append(f"{entry.name}: {e}")
        detected["frames"] = job.frame_end - job.frame_start + 1
        if containers < job.count:
            warnings.append(f"Using {containers} container(s), not {job.count}: chunks are kept at least "
                            f"{job.min_chunk} frames because each one pays 1-2 min of startup.")
        missing = unpacked_textures(entry)
        if missing is None:
            warnings.append("Texture check skipped (local Blender not found). Make sure textures are packed.")
        elif missing:
            shown = ", ".join(missing[:3]) + (" ..." if len(missing) > 3 else "")
            warnings.append(f"{len(missing)} image file(s) are not packed and will render pink in the cloud: {shown}")
        detected["textures_checked"] = missing is not None
    else:
        err = check_script(entry)
        if err:
            errors.append(err)
    return {"ok": not errors, "errors": errors, "warnings": warnings, "detected": detected}
