"""Pictures for questions and answers: only real image files are accepted (checked by their content, not just their name)."""
import os
SIGNATURES = {".png": [b"\x89PNG\r\n\x1a\n"], ".jpg": [b"\xff\xd8\xff"], ".jpeg": [b"\xff\xd8\xff"], ".gif": [b"GIF87a", b"GIF89a"], ".webp": [b"RIFF"]}
MAX_BYTES = 5 * 1024 * 1024
ALLOWED = tuple(SIGNATURES)


def check(name, data):
    """None if this is a picture the portal accepts; otherwise the reason, in plain words."""
    ext = os.path.splitext(name or "")[1].lower()
    if ext not in SIGNATURES: return f"{ext or 'no extension'} files can't be used: pictures must be PNG, JPG, GIF or WebP."
    if not data: return "the file is empty."
    if len(data) > MAX_BYTES: return f"it's {len(data) / 1048576:.1f} MB; pictures can be up to 5 MB each. Make it smaller (for example, save it as a JPG)."
    if not any(data.startswith(s) for s in SIGNATURES[ext]) or (ext == ".webp" and data[8:12] != b"WEBP"):
        return f"it isn't really a {ext[1:].upper()} picture (the file's contents don't match its name)."
    return None
