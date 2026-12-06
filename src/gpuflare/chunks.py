def split_frames(start: int, end: int, gpus: int, min_chunk: int = 20) -> list[tuple[int, int]]:
    """Inclusive (start, end) ranges: at most `gpus` chunks, none smaller than min_chunk
    (each chunk pays 1-2 min of file load + shader compile)."""
    total = end - start + 1
    n = max(1, min(gpus, total // max(1, min_chunk)))
    base, extra = divmod(total, n)
    out, cur = [], start
    for i in range(n):
        size = base + (1 if i < extra else 0)
        out.append((cur, cur + size - 1))
        cur += size
    return out
