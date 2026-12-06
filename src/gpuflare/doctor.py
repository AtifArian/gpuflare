import modal


def check(online: bool = True) -> list[tuple[bool, str]]:
    """Quick setup check. Never prints or copies the token."""
    res = []
    try:
        from modal.config import config
        has = bool(config.get("token_id"))
    except Exception:
        has = False
    res.append((has, "Modal token found" if has else "No Modal token. Run: modal setup"))
    if has and online:
        try:
            modal.Volume.from_name("gpuflare-files", create_if_missing=True, version=2).hydrate()
            res.append((True, "Modal reachable, volume 'gpuflare-files' ready"))
        except Exception as e:
            res.append((False, f"Modal call failed: {e}"))
    return res
