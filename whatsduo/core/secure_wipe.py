"""Best-effort secure deletion for app-managed session/cache directories.

Important: on SSDs, copy-on-write filesystems (btrfs, ZFS), journaling
filesystems and snapshots, overwriting a file does **not** guarantee that old
blocks are unrecoverable. This module is an explicit, best-effort mitigation
after QtWebEngine has been unloaded; full at-rest protection still requires
filesystem encryption (fscrypt/LUKS/gocryptfs). See docs/RESTRICTIONS.md.
"""

from __future__ import annotations

import os
import stat
from dataclasses import dataclass, field
from pathlib import Path

DEFAULT_MAX_FILE_BYTES = 64 * 1024 * 1024
CHUNK_BYTES = 64 * 1024


@dataclass
class WipeReport:
    files: int = 0
    overwritten: int = 0
    skipped_large: int = 0
    symlinks: int = 0
    special: int = 0
    directories: int = 0
    bytes_overwritten: int = 0
    errors: list[str] = field(default_factory=list)

    def add_error(self, message: str) -> None:
        if len(self.errors) < 20:
            self.errors.append(message)

    def as_dict(self) -> dict[str, object]:
        return {
            "files": self.files,
            "overwritten": self.overwritten,
            "skipped_large": self.skipped_large,
            "symlinks": self.symlinks,
            "special": self.special,
            "directories": self.directories,
            "bytes_overwritten": self.bytes_overwritten,
            "errors": list(self.errors),
        }


def _inside(child: Path, root: Path) -> bool:
    try:
        return os.path.commonpath([str(child.resolve()), str(root.resolve())]) == str(root.resolve())
    except (OSError, ValueError):
        return False


def overwrite_file(
    path: Path,
    *,
    passes: int = 1,
    max_bytes: int = DEFAULT_MAX_FILE_BYTES,
    chunk_size: int = CHUNK_BYTES,
) -> tuple[bool, int]:
    """Overwrite a regular file with random bytes before it is unlinked.

    Returns ``(overwritten, byte_count)``. Large files are skipped rather than
    blocking the UI for minutes; they are still unlinked by the caller.
    """
    if not (1 <= passes <= 3):
        raise ValueError("passes must be between 1 and 3")
    info = os.lstat(path)
    if not stat.S_ISREG(info.st_mode):
        return False, 0
    size = info.st_size
    if size > max_bytes:
        return False, 0
    try:
        if not (info.st_mode & stat.S_IWUSR):
            os.chmod(path, info.st_mode | stat.S_IWUSR)
        with open(path, "r+b", buffering=0) as handle:
            for _ in range(passes):
                handle.seek(0)
                remaining = size
                while remaining > 0:
                    block = os.urandom(min(chunk_size, remaining))
                    handle.write(block)
                    remaining -= len(block)
            handle.flush()
            os.fsync(handle.fileno())
    except OSError:
        return False, 0
    return True, size


def secure_delete_tree(
    path: Path | str,
    *,
    root: Path | str,
    passes: int = 1,
    max_file_bytes: int = DEFAULT_MAX_FILE_BYTES,
) -> WipeReport:
    """Recursively overwrite and delete a directory inside ``root``.

    Symlinks are never followed. The target must be a descendant of ``root``
    (Phase 4b worker profiles are one level deeper); this prevents a crafted
    account id or config value from wiping arbitrary directories.
    """
    target = Path(path)
    root_path = Path(root)
    if target.is_symlink():
        raise ValueError("Refusing to wipe a symbolic link")
    resolved_target = target.resolve()
    resolved_root = root_path.resolve()
    if resolved_target == resolved_root or not _inside(resolved_target, resolved_root):
        raise ValueError("Refusing to wipe a path outside the data root")
    report = WipeReport()
    if not target.exists():
        return report
    if not target.is_dir():
        raise ValueError("Wipe target is not a directory")

    for dirpath, dirnames, filenames in os.walk(target, topdown=False, followlinks=False):
        current = Path(dirpath)
        if not _inside(current, resolved_root):
            report.add_error(f"Skipped path outside data root: {current}")
            continue
        for name in filenames:
            file_path = current / name
            try:
                if file_path.is_symlink():
                    file_path.unlink()
                    report.symlinks += 1
                    continue
                if not _inside(file_path, resolved_root):
                    report.add_error(f"Skipped file outside data root: {file_path}")
                    continue
                info = os.lstat(file_path)
                if not stat.S_ISREG(info.st_mode):
                    file_path.unlink()
                    report.special += 1
                    continue
                report.files += 1
                overwritten, size = overwrite_file(
                    file_path, passes=passes, max_bytes=max_file_bytes
                )
                if overwritten:
                    report.overwritten += 1
                    report.bytes_overwritten += size
                else:
                    report.skipped_large += 1
                file_path.unlink()
            except OSError as exc:
                report.add_error(f"{file_path}: {exc}")
        for name in dirnames:
            dir_path = current / name
            try:
                if dir_path.is_symlink():
                    dir_path.unlink()
                    report.symlinks += 1
                else:
                    dir_path.rmdir()
                    report.directories += 1
            except OSError as exc:
                report.add_error(f"{dir_path}: {exc}")

    try:
        target.rmdir()
        report.directories += 1
    except OSError as exc:
        report.add_error(f"{target}: {exc}")
    return report
