"""Read the Blender version from a .blend header (plain, gzip or zstd)."""
from __future__ import annotations

import gzip
import re
from pathlib import Path


def _head(path: Path, n: int = 64) -> bytes:
    with open(path, "rb") as f:
        magic = f.read(4)
        f.seek(0)
        if magic[:2] == b"\x1f\x8b":
            return gzip.GzipFile(fileobj=f).read(n)
        if magic == b"\x28\xb5\x2f\xfd":
            import zstandard
            return zstandard.ZstdDecompressor().stream_reader(f).read(n)
        return f.read(n)


def blend_version(path: str | Path) -> str:
    """Return 'major.minor', e.g. '4.5' or '5.0'. Raises ValueError if not a .blend."""
    h = _head(Path(path))
    if not h.startswith(b"BLENDER"):
        raise ValueError("not a .blend file")
    # Blender 5.x: BLENDER17-01v0500   classic: BLENDER-v405 / BLENDER_v280
    m = re.match(rb"BLENDER\d\d-\d\d[vV](\d{4})", h)
    if m:
        v = m.group(1).decode()
        return f"{int(v[:2])}.{int(v[2:])}"
    m = re.match(rb"BLENDER[-_][vV](\d{3})", h)
    if m:
        v = m.group(1).decode()
        return f"{int(v[0])}.{int(v[1:])}"
    raise ValueError("unrecognised .blend header")
