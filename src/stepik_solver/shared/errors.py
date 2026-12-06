

def safe_error(exc):
    # Only allow our own reason codes. Third-party exception text may contain secrets.
    value = str(exc)
    import re
    if isinstance(exc, (ValueError, RuntimeError)) and re.fullmatch(r"[a-z_0-9]+", value):
        return value
    return type(exc).__name__
