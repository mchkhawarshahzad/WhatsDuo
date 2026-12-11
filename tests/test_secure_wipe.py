import os
import stat

import pytest

from whatsduo.core.secure_wipe import (
    DEFAULT_MAX_FILE_BYTES, WipeReport, overwrite_file, secure_delete_tree,
)


def test_overwrite_file_replaces_content(tmp_path):
    path = tmp_path / "secret.bin"
    path.write_bytes(b"super secret bytes" * 10)
    overwritten, size = overwrite_file(path)
    assert overwritten is True
    assert size == path.stat().st_size
    assert path.read_bytes() != b"super secret bytes" * 10


def test_secure_delete_tree_overwrites_and_removes_nested_files(tmp_path):
    root = tmp_path / "data"
    target = root / "acc-1"
    nested = target / "cache" / "deep"
    nested.mkdir(parents=True)
    (target / "Cookies").write_bytes(b"session-cookie-data")
    (nested / "cache.bin").write_bytes(b"cached bytes" * 20)
    (target / "link").symlink_to(tmp_path / "outside.txt")

    report = secure_delete_tree(target, root=root)
    assert isinstance(report, WipeReport)
    assert report.files == 2
    assert report.overwritten == 2
    assert report.bytes_overwritten > 0
    assert report.symlinks == 1
    assert report.directories >= 2
    assert not target.exists()
    assert root.exists()


def test_large_files_are_skipped_but_still_unlinked(tmp_path):
    root = tmp_path / "data"
    target = root / "acc-1"
    target.mkdir(parents=True)
    large = target / "large.bin"
    # Sparse file: no multi-megabyte allocation in the test.
    with large.open("wb") as handle:
        handle.truncate(DEFAULT_MAX_FILE_BYTES + 1)
    report = secure_delete_tree(target, root=root)
    assert report.files == 1
    assert report.overwritten == 0
    assert report.skipped_large == 1
    assert not large.exists()
    assert not target.exists()


def test_path_safety_and_special_files(tmp_path):
    root = tmp_path / "data"
    root.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()

    with pytest.raises(ValueError):
        secure_delete_tree(outside, root=root)
    with pytest.raises(ValueError):
        secure_delete_tree(root, root=root)

    link = root / "acc-link"
    link.symlink_to(outside, target_is_directory=True)
    with pytest.raises(ValueError):
        secure_delete_tree(link, root=root)

    target = root / "acc-1"
    target.mkdir()
    fifo = target / "socket"
    os.mkfifo(fifo)
    report = secure_delete_tree(target, root=root)
    assert report.special == 1
    assert report.files == 0
    assert not target.exists()


def test_missing_target_returns_empty_report(tmp_path):
    root = tmp_path / "data"
    root.mkdir()
    report = secure_delete_tree(root / "missing", root=root)
    assert report.as_dict()["files"] == 0
    assert report.as_dict()["errors"] == []


def test_overwrite_file_rejects_bad_pass_count(tmp_path):
    path = tmp_path / "file.bin"
    path.write_bytes(b"x")
    with pytest.raises(ValueError):
        overwrite_file(path, passes=0)
    assert stat.S_ISREG(path.stat().st_mode)
