"""job.toml: the single contract shared by the CLI and the UI."""
from __future__ import annotations

from dataclasses import dataclass, asdict, fields
from pathlib import Path

try:
    import tomllib
except ModuleNotFoundError:  # py3.10
    import tomli as tomllib

MODES = ("blender", "script")


@dataclass
class Job:
    mode: str = "script"          # blender | script
    gpu: str = "L4"
    count: int = 1
    max_cost: float = 5.0         # USD, becomes a server-side timeout
    entry: str = ""               # .blend file or .py/.ipynb script
    data: str = ""                # optional local data folder (script mode)
    requirements: str = ""        # optional requirements.txt
    project: str = ""             # script mode: folder uploaded next to the script so it can import its own files
    frame_start: int = 1          # blender only
    frame_end: int = 1
    min_chunk: int = 20           # each chunk pays 1-2 min startup
    fps: int = 24                 # used by the optional LOCAL join
    device: str = "OPTIX"         # cycles device; ignored by Eevee
    blender_build: str = ""       # e.g. 5.2.1; default = detected major.minor + .0

    def validate(self) -> None:
        if self.mode not in MODES:
            raise ValueError(f"mode must be one of {MODES}")
        if self.count < 1:
            raise ValueError("count must be >= 1")
        if self.max_cost <= 0:
            raise ValueError("max_cost must be > 0")
        if not self.entry:
            raise ValueError("entry is required")
        if self.mode == "blender" and self.frame_end < self.frame_start:
            raise ValueError("frame_end < frame_start")
        if self.project and self.mode != "script":
            raise ValueError("project is only for script jobs")


def from_toml(text: str) -> Job:
    raw = tomllib.loads(text)
    known = {f.name for f in fields(Job)}
    extra = set(raw) - known
    if extra:
        raise ValueError(f"unknown keys in job.toml: {sorted(extra)}")
    job = Job(**raw)
    job.validate()
    return job


def to_toml(job: Job) -> str:
    def val(v):
        if isinstance(v, bool):
            return "true" if v else "false"
        if isinstance(v, str):
            return '"' + v.replace("\\", "/").replace('"', '\\"') + '"'  # as_posix paths
        return repr(v)
    return "".join(f"{k} = {val(v)}\n" for k, v in asdict(job).items())


def load(path: str | Path) -> Job:
    return from_toml(Path(path).read_text(encoding="utf-8"))


def dump(job: Job, path: str | Path) -> None:
    Path(path).write_text(to_toml(job), encoding="utf-8")
