"""Tests for the non-destructive SSH update helper."""

import os
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "update-over-ssh.sh"


def _run(args, *, env=None):
    return subprocess.run(args, capture_output=True, text=True, env=env)


def _git(repo, *args):
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        check=True, capture_output=True, text=True,
    ).stdout.strip()


def _make_repo(tmp_path):
    bare = tmp_path / "remote.git"
    subprocess.run(
        ["git", "init", "--bare", str(bare)],
        check=True, capture_output=True, text=True,
    )
    subprocess.run(
        ["git", "-C", str(bare), "symbolic-ref", "HEAD", "refs/heads/main"],
        check=True, capture_output=True, text=True,
    )
    seed = tmp_path / "seed"
    subprocess.run(
        ["git", "clone", str(bare), str(seed)],
        check=True, capture_output=True, text=True,
    )
    _git(seed, "config", "user.email", "test@example.com")
    _git(seed, "config", "user.name", "Test")
    (seed / "version.txt").write_text("one\n", encoding="utf-8")
    _git(seed, "add", "version.txt")
    _git(seed, "commit", "-m", "one")
    _git(seed, "push", "origin", "main")
    checkout = tmp_path / "checkout"
    subprocess.run(
        ["git", "clone", str(bare), str(checkout)],
        check=True, capture_output=True, text=True,
    )
    return bare, seed, checkout


def _fake_ssh(tmp_path, *, fail_if_called=False):
    bindir = tmp_path / "bin"
    bindir.mkdir(exist_ok=True)
    fake = bindir / "ssh"
    body = "exit 99\n" if fail_if_called else "exec bash -s\n"
    fake.write_text("#!/usr/bin/env bash\n" + body, encoding="utf-8")
    fake.chmod(0o755)
    env = os.environ.copy()
    env["PATH"] = f"{bindir}{os.pathsep}{env['PATH']}"
    return env


def test_script_is_executable_and_shell_valid():
    assert SCRIPT.is_file()
    assert SCRIPT.stat().st_mode & 0o111
    result = _run(["bash", "-n", str(SCRIPT)])
    assert result.returncode == 0, result.stderr


def test_help_and_argument_validation():
    result = _run([str(SCRIPT), "--help"])
    assert result.returncode == 0
    assert "Usage: scripts/update-over-ssh.sh" in result.stdout
    assert "--dry-run" in result.stdout

    missing = _run([str(SCRIPT)])
    assert missing.returncode == 2
    assert "Expected USER@HOST and REMOTE_DIR" in missing.stderr

    relative = _run([str(SCRIPT), "deploy@example.org", "relative/path"])
    assert relative.returncode == 2
    assert "absolute path" in relative.stderr


def test_dry_run_prints_script_without_invoking_ssh(tmp_path):
    env = _fake_ssh(tmp_path, fail_if_called=True)
    result = _run(
        [str(SCRIPT), "--dry-run", "deploy@example.org", "/opt/WhatsDuo"],
        env=env,
    )
    assert result.returncode == 0, result.stderr
    assert "Would run:" in result.stdout
    assert "git@github.com:mchkhawarshahzad/WhatsDuo.git" in result.stdout
    assert "merge --ff-only FETCH_HEAD" in result.stdout
    assert "reset --hard" not in result.stdout
    assert "git clean" not in result.stdout


def test_update_fast_forwards_clean_remote_checkout(tmp_path):
    bare, seed, checkout = _make_repo(tmp_path)
    (seed / "version.txt").write_text("two\n", encoding="utf-8")
    _git(seed, "add", "version.txt")
    _git(seed, "commit", "-m", "two")
    _git(seed, "push", "origin", "main")
    before = _git(checkout, "rev-parse", "HEAD")

    env = _fake_ssh(tmp_path)
    result = _run(
        [
            str(SCRIPT), "--git-url", str(bare), "--ref", "main",
            "--skip-deps", "dummy@host", str(checkout),
        ],
        env=env,
    )
    assert result.returncode == 0, result.stderr
    assert (checkout / "version.txt").read_text(encoding="utf-8") == "two\n"
    after = _git(checkout, "rev-parse", "HEAD")
    assert after != before
    assert after == _git(seed, "rev-parse", "HEAD")
    assert "Updated" in result.stdout


def test_update_refuses_dirty_remote_checkout(tmp_path):
    bare, seed, checkout = _make_repo(tmp_path)
    (checkout / "local-notes.txt").write_text("do not touch\n", encoding="utf-8")
    before = _git(checkout, "rev-parse", "HEAD")

    env = _fake_ssh(tmp_path)
    result = _run(
        [
            str(SCRIPT), "--git-url", str(bare), "--ref", "main",
            "--skip-deps", "dummy@host", str(checkout),
        ],
        env=env,
    )
    assert result.returncode != 0
    assert "Refusing to update" in result.stderr
    assert _git(checkout, "rev-parse", "HEAD") == before
