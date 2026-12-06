"""Render a Blender file on Modal GPUs. Split frames across containers, join with ffmpeg.

Setup (one time):
    pip install modal
    python3 -m modal setup
    modal volume create blender-files
    modal volume put blender-files scene.blend

Run:
    modal run render_blender.py --blend scene.blend --start 1 --end 240 --chunks 10 --fps 24

Download:
    modal volume get blender-files scene.mp4
"""
import math
import subprocess
from pathlib import Path

import modal

BLENDER_URL = "https://download.blender.org/release/Blender5.2/blender-5.2.0-linux-x64.tar.xz"

app = modal.App("blender-render")
vol = modal.Volume.from_name("blender-files", create_if_missing=True)

image = (
    modal.Image.debian_slim(python_version="3.11")
    .apt_install(
        "wget", "xz-utils", "ffmpeg", "libx11-6", "libxi6", "libxxf86vm1",
        "libxfixes3", "libxrender1", "libgl1", "libxkbcommon0", "libsm6", "libegl1",
    )
    .run_commands(
        f"wget -q {BLENDER_URL} -O /tmp/blender.tar.xz",
        "mkdir -p /opt/blender && tar -xf /tmp/blender.tar.xz -C /opt/blender --strip-components=1",
        "rm /tmp/blender.tar.xz",
    )
)


@app.function(image=image, gpu="L40S", volumes={"/data": vol}, timeout=2 * 60 * 60)
def render_chunk(blend: str, start: int, end: int, device: str) -> str:
    stem = Path(blend).stem
    vol.reload()
    cmd = [
        "/opt/blender/blender", "-b", f"/data/{blend}",
        "-o", f"/data/frames_{stem}/frame_####",
        "-F", "PNG",
        "-s", str(start), "-e", str(end), "-a",
        "--", "--cycles-device", device,
    ]
    subprocess.run(cmd, check=True)
    vol.commit()
    return f"frames {start}-{end} done"


@app.function(image=image, volumes={"/data": vol}, timeout=60 * 60)
def join(blend: str, start: int, fps: int) -> str:
    stem = Path(blend).stem
    vol.reload()
    out = f"/data/{stem}.mp4"
    subprocess.run(
        [
            "ffmpeg", "-y", "-framerate", str(fps), "-start_number", str(start),
            "-i", f"/data/frames_{stem}/frame_%04d.png",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "18", out,
        ],
        check=True,
    )
    vol.commit()
    return f"{stem}.mp4"


@app.local_entrypoint()
def main(
    blend: str,
    start: int,
    end: int,
    chunks: int = 10,
    fps: int = 24,
    device: str = "OPTIX",
    join_video: bool = False,
):
    size = math.ceil((end - start + 1) / chunks)
    jobs, s = [], start
    while s <= end:
        e = min(s + size - 1, end)
        jobs.append((blend, s, e, device))
        s = e + 1
    for msg in render_chunk.starmap(jobs):
        print(msg)
    if join_video:   # the Reddit4Chan pipeline encodes locally (finish.sh), so the join is off by default
        print("Video file in volume:", join.remote(blend, start, fps))
