"""Safe download path helpers."""

from __future__ import annotations

import os
import re
from pathlib import Path

CONTROL_CHARS = re.compile(r"[\x00-\x1f\x7f]")
MAX_FILENAME_LENGTH = 180


def expand_dir(value: str) -> Path:
    return Path(os.path.expanduser(value or "~/Downloads")).expanduser()


def sanitize_filename(name: str) -> str:
    """Strip path components and control characters from a suggested name."""
    if not isinstance(name, str):
        return "download"
    clean = CONTROL_CHARS.sub("_", name.replace("\\", "/").split("/")[-1]).strip()
    clean = clean.replace("\u202e", "_")
    if clean in ("", ".", ".."):
        return "download"
    stem, dot, ext = clean.rpartition(".")
    if dot and len(stem) > MAX_FILENAME_LENGTH:
        clean = stem[:MAX_FILENAME_LENGTH] + "." + ext
    else:
        clean = clean[:MAX_FILENAME_LENGTH]
    return clean


def unique_path(directory: Path, filename: str) -> Path:
    """Return a non-clobbering path inside ``directory``."""
    candidate = directory / sanitize_filename(filename)
    if not candidate.exists():
        return candidate
    stem, suffix = candidate.stem, candidate.suffix
    for index in range(1, 1000):
        candidate = directory / f"{stem} ({index}){suffix}"
        if not candidate.exists():
            return candidate
    raise FileExistsError(f"Could not find a free filename for {filename!r}")


def within_directory(path: Path, root: Path) -> bool:
    try:
        return os.path.commonpath([str(path.resolve()), str(root.resolve())]) == str(root.resolve())
    except (ValueError, OSError):
        return False
