"""Tests for scripts/update.sh — the local, in-place update command.

The contract under test:

* it works from the existing checkout and refuses anything that is not one;
* it refuses to run when the checkout has uncommitted or untracked changes;
* it only ever fast-forwards — never reset, clean, force-pull, stash or
  branch switch;
* it never changes the configured origin, so HTTPS and SSH remotes both
  keep working exactly as the user configured them;
* it never touches user data (which lives outside the checkout);
* it reports the old and the new version clearly.

Everything runs against local temporary Git repositories. No network access
is used and the repository under test is never modified.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
UPDATE_SH = REPO_ROOT / "scripts" / "update.sh"


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


def _git(cwd: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", *args], cwd=cwd, capture_output=True, text=True, check=True
    )
    return result.stdout.strip()


def _run(args: list[str], *, timeout: int = 180, env: dict | None = None):
    return subprocess.run(
        ["bash", str(UPDATE_SH), *args],
        capture_output=True,
        text=True,
        timeout=timeout,
        stdin=subprocess.DEVNULL,
        env={**os.environ, "LC_ALL": "C", "LANG": "C", **(env or {})},
    )


def _make_remote(tmp_path: Path) -> Path:
    """A bare remote plus a seed checkout carrying a WhatsDuo-like tree."""
    remote = tmp_path / "remote.git"
    subprocess.run(["git", "init", "-q", "--bare", str(remote)], check=True)
    subprocess.run(
        ["git", "-C", str(remote), "symbolic-ref", "HEAD", "refs/heads/main"],
        check=True,
    )
    seed = tmp_path / "seed"
    subprocess.run(["git", "clone", "-q", str(remote), str(seed)], check=True)
    (seed / "whatsduo").mkdir()
    (seed / "whatsduo" / "__init__.py").write_text(
        '__version__ = "1.0.0"\n', encoding="utf-8"
    )
    (seed / "marker.txt").write_text("one\n", encoding="utf-8")
    (seed / "requirements.txt").write_text("cryptography>=42\n", encoding="utf-8")
    _git(seed, "add", "-A")
    _git(
        seed, "-c", "user.email=t@example.com", "-c", "user.name=T",
        "commit", "-qm", "seed",
    )
    _git(seed, "push", "-q", "origin", "main")
    return remote


def _make_checkout(tmp_path: Path, remote: Path) -> Path:
    checkout = tmp_path / "checkout"
    subprocess.run(["git", "clone", "-q", str(remote), str(checkout)], check=True)
    return checkout


def _advance(seed: Path, message: str = "two") -> None:
    (seed / "marker.txt").write_text(f"{message}\n", encoding="utf-8")
    (seed / "whatsduo" / "__init__.py").write_text(
        '__version__ = "2.0.0"\n', encoding="utf-8"
    )
    _git(seed, "add", "-A")
    _git(
        seed, "-c", "user.email=t@example.com", "-c", "user.name=T",
        "commit", "-qm", message,
    )
    _git(seed, "push", "-q", "origin", "main")


# ---------------------------------------------------------------------------
# basic contract
# ---------------------------------------------------------------------------


def test_update_script_syntax_and_permissions():
    assert subprocess.run(
        ["bash", "-n", str(UPDATE_SH)], capture_output=True
    ).returncode == 0
    assert UPDATE_SH.stat().st_mode & 0o111, "update.sh must be executable"


def test_update_help_documents_the_safety_guarantees():
    result = _run(["--help"])
    assert result.returncode == 0
    assert "scripts/update.sh" in result.stdout
    lowered = result.stdout.lower()
    for needle in (
        "--dry-run",
        "--skip-deps",
        "--ref",
        "--git-url",
        "never resets",
        "update-over-ssh.sh",
    ):
        assert needle.lower() in lowered, f"help must mention {needle}"


def test_update_usage_errors_exit_2():
    assert _run(["--nonsense"]).returncode == 2
    assert _run(["--dir"]).returncode == 2
    assert _run(["--ref"]).returncode == 2


# ---------------------------------------------------------------------------
# fast-forward behaviour
# ---------------------------------------------------------------------------


def test_dry_run_reports_the_plan_and_changes_nothing(tmp_path):
    remote = _make_remote(tmp_path)
    checkout = _make_checkout(tmp_path, remote)
    seed = tmp_path / "seed"
    _advance(seed)

    before = _git(checkout, "rev-parse", "HEAD")
    result = _run(["--dir", str(checkout), "--dry-run", "--skip-deps"])
    assert result.returncode == 0
    assert "Dry run" in result.stdout
    assert "fetch" in result.stdout
    assert "merge --ff-only" in result.stdout
    assert _git(checkout, "rev-parse", "HEAD") == before, "dry run must not move HEAD"
    assert (checkout / "marker.txt").read_text(encoding="utf-8") == "one\n"


def test_update_fast_forwards_and_reports_old_and_new_version(tmp_path):
    remote = _make_remote(tmp_path)
    checkout = _make_checkout(tmp_path, remote)
    _advance(tmp_path / "seed")

    old = _git(checkout, "rev-parse", "HEAD")
    result = _run(["--dir", str(checkout), "--skip-deps"])
    assert result.returncode == 0, result.stdout + result.stderr
    new = _git(checkout, "rev-parse", "HEAD")
    assert new != old, "HEAD must have moved forward"
    assert (checkout / "marker.txt").read_text(encoding="utf-8") == "two\n"
    # Old and new version are both shown.
    assert "before:" in result.stdout and "after" in result.stdout
    assert "1.0.0" in result.stdout
    assert "2.0.0" in result.stdout
    # The update is described as a fast-forward.
    assert "fast-forward" in result.stdout.lower()


def test_update_is_a_no_op_when_already_up_to_date(tmp_path):
    remote = _make_remote(tmp_path)
    checkout = _make_checkout(tmp_path, remote)
    before = _git(checkout, "rev-parse", "HEAD")

    result = _run(["--dir", str(checkout), "--skip-deps"])
    assert result.returncode == 0
    assert "up to date" in result.stdout
    assert _git(checkout, "rev-parse", "HEAD") == before


def test_update_creates_a_virtual_environment_when_missing(tmp_path):
    remote = _make_remote(tmp_path)
    checkout = _make_checkout(tmp_path, remote)
    _advance(tmp_path / "seed")

    result = _run(["--dir", str(checkout)])  # no --skip-deps
    assert result.returncode == 0, result.stdout + result.stderr
    assert (checkout / ".venv").is_dir(), "the venv must be refreshed/created"


def test_update_skip_deps_leaves_the_environment_alone(tmp_path):
    remote = _make_remote(tmp_path)
    checkout = _make_checkout(tmp_path, remote)
    _advance(tmp_path / "seed")

    result = _run(["--dir", str(checkout), "--skip-deps"])
    assert result.returncode == 0
    assert not (checkout / ".venv").exists(), "--skip-deps must not build a venv"


# ---------------------------------------------------------------------------
# safety: refusals
# ---------------------------------------------------------------------------


def test_update_refuses_uncommitted_changes(tmp_path):
    remote = _make_remote(tmp_path)
    checkout = _make_checkout(tmp_path, remote)
    _advance(tmp_path / "seed")

    (checkout / "marker.txt").write_text("locally edited\n", encoding="utf-8")
    before = _git(checkout, "rev-parse", "HEAD")

    result = _run(["--dir", str(checkout), "--skip-deps"])
    assert result.returncode == 1
    assert "local changes" in result.stderr
    assert "marker.txt" in result.stderr, "the offending file must be named"
    assert _git(checkout, "rev-parse", "HEAD") == before
    assert (checkout / "marker.txt").read_text(encoding="utf-8") == "locally edited\n"


def test_update_refuses_untracked_files(tmp_path):
    """Untracked files block the update — nothing is ever cleaned away."""
    remote = _make_remote(tmp_path)
    checkout = _make_checkout(tmp_path, remote)
    _advance(tmp_path / "seed")

    (checkout / "my-notes.txt").write_text("keep me\n", encoding="utf-8")
    before = _git(checkout, "rev-parse", "HEAD")

    result = _run(["--dir", str(checkout), "--skip-deps"])
    assert result.returncode == 1
    assert "my-notes.txt" in result.stderr
    assert _git(checkout, "rev-parse", "HEAD") == before
    assert (checkout / "my-notes.txt").exists(), "untracked files must survive"
    assert (checkout / "marker.txt").read_text(encoding="utf-8") == "one\n", (
        "the update must not have been applied"
    )


def test_update_refuses_to_fast_forward_a_diverged_branch(tmp_path):
    remote = _make_remote(tmp_path)
    checkout = _make_checkout(tmp_path, remote)
    seed = tmp_path / "seed"

    # Remote-only commit.
    (seed / "remote-only.txt").write_text("r\n", encoding="utf-8")
    _git(seed, "add", "-A")
    _git(seed, "-c", "user.email=t@e.com", "-c", "user.name=T",
         "commit", "-qm", "remote")
    _git(seed, "push", "-q", "origin", "main")

    # Local-only commit.
    _git(checkout, "config", "user.email", "t@e.com")
    _git(checkout, "config", "user.name", "T")
    (checkout / "local-only.txt").write_text("l\n", encoding="utf-8")
    _git(checkout, "add", "-A")
    _git(checkout, "commit", "-qm", "local")

    local_before = _git(checkout, "rev-parse", "HEAD")
    remote_before = _git(seed, "rev-parse", "HEAD")

    result = _run(["--dir", str(checkout), "--skip-deps"])
    assert result.returncode == 1
    assert "fast-forward" in result.stderr.lower()
    assert _git(checkout, "rev-parse", "HEAD") == local_before, (
        "a diverged branch must never be forced"
    )
    assert (checkout / "local-only.txt").exists(), "local work must survive"
    assert _git(seed, "rev-parse", "HEAD") == remote_before


def test_update_refuses_a_directory_that_is_not_a_git_checkout(tmp_path):
    plain = tmp_path / "plain"
    plain.mkdir()
    result = _run(["--dir", str(plain)])
    assert result.returncode == 1
    assert "Not a Git checkout" in result.stderr


def test_update_refuses_a_git_repo_that_is_not_whatsduo(tmp_path):
    other = tmp_path / "other"
    other.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=other, check=True)
    (other / "README.md").write_text("some other project\n", encoding="utf-8")
    result = _run(["--dir", str(other)])
    assert result.returncode == 1
    assert "not a WhatsDuo checkout" in result.stderr


def test_update_refuses_a_detached_head_and_asks_for_a_ref(tmp_path):
    remote = _make_remote(tmp_path)
    checkout = _make_checkout(tmp_path, remote)
    _git(checkout, "checkout", "-q", "--detach", "HEAD")
    result = _run(["--dir", str(checkout), "--skip-deps"])
    assert result.returncode == 1
    assert "detached" in result.stderr
    assert "--ref" in result.stderr


# ---------------------------------------------------------------------------
# remotes and branch safety
# ---------------------------------------------------------------------------


def test_update_never_changes_the_configured_origin(tmp_path):
    remote = _make_remote(tmp_path)
    checkout = _make_checkout(tmp_path, remote)
    _advance(tmp_path / "seed")

    before = _git(checkout, "remote", "get-url", "origin")
    result = _run(["--dir", str(checkout), "--skip-deps"])
    assert result.returncode == 0
    after = _git(checkout, "remote", "get-url", "origin")
    assert before == after
    assert _git(checkout, "remote") == "origin", "no extra remotes may appear"


def test_update_can_fetch_from_an_explicit_url_without_touching_origin(tmp_path):
    remote = _make_remote(tmp_path)
    checkout = _make_checkout(tmp_path, remote)
    _advance(tmp_path / "seed")

    origin_before = _git(checkout, "remote", "get-url", "origin")
    result = _run(
        ["--dir", str(checkout), "--git-url", str(remote), "--skip-deps"]
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert _git(checkout, "remote", "get-url", "origin") == origin_before
    assert (checkout / "marker.txt").read_text(encoding="utf-8") == "two\n"


def test_update_stays_on_the_current_branch(tmp_path):
    remote = _make_remote(tmp_path)
    checkout = _make_checkout(tmp_path, remote)
    _advance(tmp_path / "seed")

    branch_before = _git(checkout, "rev-parse", "--abbrev-ref", "HEAD")
    result = _run(["--dir", str(checkout), "--skip-deps"])
    assert result.returncode == 0
    assert _git(checkout, "rev-parse", "--abbrev-ref", "HEAD") == branch_before
    assert branch_before == "main"


def test_update_can_target_an_explicit_ref(tmp_path):
    remote = _make_remote(tmp_path)
    checkout = _make_checkout(tmp_path, remote)
    _advance(tmp_path / "seed")

    result = _run(["--dir", str(checkout), "--ref", "main", "--skip-deps"])
    assert result.returncode == 0
    assert (checkout / "marker.txt").read_text(encoding="utf-8") == "two\n"


def test_update_reports_an_unknown_ref_clearly(tmp_path):
    remote = _make_remote(tmp_path)
    checkout = _make_checkout(tmp_path, remote)
    before = _git(checkout, "rev-parse", "HEAD")

    result = _run(["--dir", str(checkout), "--ref", "no-such-branch", "--skip-deps"])
    assert result.returncode == 1
    assert "Fetch failed" in result.stderr
    assert "no-such-branch" in result.stderr
    assert _git(checkout, "rev-parse", "HEAD") == before


# ---------------------------------------------------------------------------
# user data must never be touched
# ---------------------------------------------------------------------------


def test_update_leaves_user_data_outside_the_checkout_untouched(tmp_path):
    """User data lives outside the checkout; an update must not affect it."""
    data_home = tmp_path / "xdgdata"
    config_home = tmp_path / "xdgconfig"
    (data_home / "WhatsDuo").mkdir(parents=True)
    (data_home / "WhatsDuo" / "accounts.json").write_text("[]\n", encoding="utf-8")
    (config_home).mkdir(parents=True)
    (config_home / "settings.ini").write_text("[ui]\n", encoding="utf-8")

    remote = _make_remote(tmp_path)
    checkout = _make_checkout(tmp_path, remote)
    _advance(tmp_path / "seed")

    env = {"XDG_DATA_HOME": str(data_home), "XDG_CONFIG_HOME": str(config_home)}
    result = _run(["--dir", str(checkout), "--skip-deps"], env=env)
    assert result.returncode == 0, result.stdout + result.stderr

    assert (data_home / "WhatsDuo" / "accounts.json").read_text(
        encoding="utf-8"
    ) == "[]\n"
    assert (config_home / "settings.ini").read_text(encoding="utf-8") == "[ui]\n"
    assert (checkout / "whatsduo" / "__init__.py").is_file()


def test_update_does_not_launch_when_already_running(tmp_path):
    """--launch must never start a second instance."""
    remote = _make_remote(tmp_path)
    checkout = _make_checkout(tmp_path, remote)
    _advance(tmp_path / "seed")

    # Shim pgrep so the script sees a running instance.
    shim_dir = tmp_path / "bin"
    shim_dir.mkdir()
    pgrep = shim_dir / "pgrep"
    pgrep.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    pgrep.chmod(0o755)

    env = {"PATH": f"{shim_dir}{os.pathsep}{os.environ['PATH']}"}
    result = _run(["--dir", str(checkout), "--skip-deps", "--launch"], env=env)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "already running" in result.stdout
    assert "not starting a second copy" in result.stdout


# ---------------------------------------------------------------------------
# never block on a credential prompt
# ---------------------------------------------------------------------------


def _git_fetch_env_probe(tmp_path: Path, checkout: Path):
    """Put a `git` shim on PATH that records the env of a `fetch` call.

    Everything else is delegated to the real git, so the script's normal
    read-only checks still work. The shim exits 1 on fetch so the script
    reaches its failure path.
    """
    real_git = shutil.which("git") or "/usr/bin/git"
    shim_dir = tmp_path / "bin"
    shim_dir.mkdir(exist_ok=True)
    dump = tmp_path / "fetch-env.txt"
    shim = shim_dir / "git"
    shim.write_text(
        "#!/bin/sh\n"
        'for arg in "$@"; do\n'
        '  if [ "$arg" = "fetch" ]; then\n'
        f'    env > "{dump}"\n'
        "    exit 1\n"
        "  fi\n"
        "done\n"
        f'exec {real_git} "$@"\n',
        encoding="utf-8",
    )
    shim.chmod(0o755)
    return shim_dir, dump


def test_update_fetch_never_prompts_for_credentials(tmp_path):
    """Even if the caller asks for prompts, the update must not use them.

    The repository is public, so a username/password prompt is always wrong
    here — and a prompt in an unattended update is a hang, not a recovery.
    """
    remote = _make_remote(tmp_path)
    checkout = _make_checkout(tmp_path, remote)
    shim_dir, dump = _git_fetch_env_probe(tmp_path, checkout)

    env = {
        "PATH": f"{shim_dir}{os.pathsep}{os.environ['PATH']}",
        # The caller explicitly asks for interactive prompts…
        "GIT_TERMINAL_PROMPT": "1",
        "GIT_ASKPASS": "/usr/bin/ssh-askpass",
        "GCM_INTERACTIVE": "always",
        "GIT_SSH_COMMAND": "ssh -oBatchMode=yes",
    }
    result = _run(["--dir", str(checkout), "--skip-deps"], env=env)

    assert dump.exists(), "the fetch must have been reached"
    assert result.returncode == 1
    fetched = dict(
        line.split("=", 1)
        for line in dump.read_text(encoding="utf-8").splitlines()
        if "=" in line
    )
    assert fetched.get("GIT_TERMINAL_PROMPT") == "0"
    assert fetched.get("GIT_ASKPASS") == "/bin/false"
    assert fetched.get("GCM_INTERACTIVE") == "never"


def test_update_fetch_failure_says_no_credentials_are_needed(tmp_path):
    remote = _make_remote(tmp_path)
    checkout = _make_checkout(tmp_path, remote)

    result = _run(
        ["--dir", str(checkout), "--git-url", str(tmp_path / "no-such-remote.git"),
         "--skip-deps"]
    )
    assert result.returncode == 1
    assert "Fetch failed" in result.stderr
    assert "no username or password is ever needed" in result.stderr
    assert "never prompts" in result.stderr
    assert "remote -v" in result.stderr, "must say how to inspect the origin"
    # Nothing was changed.
    assert (checkout / "marker.txt").read_text(encoding="utf-8") == "one\n"


def test_update_respects_a_custom_ssh_command(tmp_path):
    """A caller-supplied GIT_SSH_COMMAND (jump host, wrapper) is kept."""
    remote = _make_remote(tmp_path)
    checkout = _make_checkout(tmp_path, remote)
    shim_dir, dump = _git_fetch_env_probe(tmp_path, checkout)

    env = {
        "PATH": f"{shim_dir}{os.pathsep}{os.environ['PATH']}",
        "GIT_SSH_COMMAND": "ssh -J bastion.example.org",
    }
    _run(["--dir", str(checkout), "--skip-deps"], env=env)

    assert dump.exists()
    fetched = dict(
        line.split("=", 1)
        for line in dump.read_text(encoding="utf-8").splitlines()
        if "=" in line
    )
    assert fetched.get("GIT_SSH_COMMAND") == "ssh -J bastion.example.org"
