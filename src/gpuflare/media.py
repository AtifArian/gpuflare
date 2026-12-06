"""Small file helpers shared by the engine and the API."""
from __future__ import annotations

from pathlib import Path

_PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
_IEND_TAIL = b"\x00\x00\x00\x00IEND\xaeB`\x82"  # the fixed 12-byte IEND chunk that ends every PNG


def png_complete(path: str | Path) -> bool:
    """True only for a whole PNG: right signature and the closing IEND chunk present.
    A frame still being written (or half-synced from the volume) fails this check."""
    try:
        size = Path(path).stat().st_size
        if size < len(_PNG_MAGIC) + len(_IEND_TAIL):
            return False
        with open(path, "rb") as f:
            if f.read(8) != _PNG_MAGIC:
                return False
            f.seek(-len(_IEND_TAIL), 2)
            return f.read() == _IEND_TAIL
    except OSError:
        return False
