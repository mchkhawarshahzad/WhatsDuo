"""Tests for scripts/install.sh and scripts/uninstall.sh.

These cover the safety properties that matter most for an ordinary user:

* the installer and uninstaller refuse to run as root;
* nothing is ever written into, or deleted from, a directory that does not
  look like a WhatsDuo installation;
* an existing installation is detected and offered an update instead of
  being cloned over;
* the uninstaller never touches user data (accounts, QR logins, cookies,
  settings, downloads) and never deletes without an explicit confirmation.

Every test uses a temporary directory. Nothing here touches the network,
the real ``$HOME``, or the repository under test.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
INSTALL_SH = REPO_ROOT / "scripts" / "install.sh"
UNINSTALL_SH = REPO_ROOT / "scripts" / "uninstall.sh"


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


def _run(script: Path, args: list[str], *, input: str | None = None, timeout: int = 120):
    """Run one of the lifecycle scripts with a closed stdin by default.

    A non-interactive stdin matters: it guarantees the scripts see no tty,
    so tests around "must not delete without --yes" behave the same way in
    CI and locally. When ``input`` is given it is used instead, which also
    keeps stdin non-interactive.
    """
    kwargs: dict = {"input": input} if input is not None else {"stdin": subprocess.DEVNULL}
    return subprocess.run(
        ["bash", str(script), *args],
        capture_output=True,
        text=True,
        timeout=timeout,
        env={**os.environ, "LC_ALL": "C", "LANG": "C"},
        **kwargs,
    )


def _install(args: list[str], **kw):
    return _run(INSTALL_SH, args, **kw)


def _uninstall(args: list[str], **kw):
    return _run(UNINSTALL_SH, args, **kw)


def _fake_id(tmp_path: Path, uid: str) -> Path:
    """Build a PATH shim so ``id -u`` reports the requested uid."""
    real_id = shutil.which("id") or "/usr/bin/id"
    shim = tmp_path / "bin" / "id"
    shim.parent.mkdir(parents=True, exist_ok=True)
    shim.write_text(
        "#!/bin/sh\n"
        f'if [ "$1" = "-u" ]; then echo {uid}; exit 0; fi\n'
        f'exec {real_id} "$@"\n',
        encoding="utf-8",
    )
    shim.chmod(0o755)
    return shim.parent


def _make_app_tree(path: Path, *, git: bool, venv: bool = True) -> Path:
    """Create a directory that looks like an installed WhatsDuo.

    ``venv=True`` (the default) models a *completed* installation, which is
    what install.sh must recognise before offering to update it. Pass
    ``venv=False`` to model a checkout that has only just been cloned.
    """
    (path / "whatsduo").mkdir(parents=True, exist_ok=True)
    (path / "whatsduo" / "__init__.py").write_text(
        '__version__ = "9.9.9"\n', encoding="utf-8"
    )
    (path / "requirements.txt").write_text("cryptography>=42\n", encoding="utf-8")
    (path / "scripts").mkdir(parents=True, exist_ok=True)
    # A stub update.sh lets us observe whether install.sh hands off to it.
    update = path / "scripts" / "update.sh"
    update.write_text("#!/usr/bin/env bash\necho UPDATE_SH_RAN\n", encoding="utf-8")
    update.chmod(0o755)
    # A stub launcher so install-user-desktop.sh never needs a display.
    launcher = path / "scripts" / "install-user-desktop.sh"
    launcher.write_text("#!/usr/bin/env bash\nexit 0\n", encoding="utf-8")
    launcher.chmod(0o755)
    if git:
        subprocess.run(
            ["git", "init", "-q"], cwd=path, check=True, capture_output=True
        )
        subprocess.run(
            ["git", "add", "-A"], cwd=path, check=True, capture_output=True
        )
        subprocess.run(
            ["git", "-c", "user.email=t@example.com", "-c", "user.name=T",
             "commit", "-qm", "seed"],
            cwd=path,
            check=True,
            capture_output=True,
        )
    if venv:
        _stub_venv(path)
    return path


def _stub_venv(path: Path) -> None:
    """Create a minimal .venv/bin that install.sh will recognise as present."""
    bin_dir = path / ".venv" / "bin"
    bin_dir.mkdir(parents=True, exist_ok=True)
    for name in ("python", "pip"):
        tool = bin_dir / name
        tool.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        tool.chmod(0o755)


def _make_remote(tmp_path: Path) -> tuple[Path, Path]:
    """Create a bare remote plus a seed checkout that mimics the project."""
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
    (seed / "scripts").mkdir()
    (seed / "requirements.txt").write_text("cryptography>=42\n", encoding="utf-8")
    launcher = seed / "scripts" / "install-user-desktop.sh"
    launcher.write_text("#!/usr/bin/env bash\nexit 0\n", encoding="utf-8")
    launcher.chmod(0o755)
    subprocess.run(["git", "add", "-A"], cwd=seed, check=True)
    subprocess.run(
        ["git", "-c", "user.email=t@example.com", "-c", "user.name=T",
         "commit", "-qm", "seed"],
        cwd=seed, check=True, capture_output=True,
    )
    subprocess.run(
        ["git", "-C", str(seed), "push", "-q", "origin", "main"], check=True
    )
    return remote, seed


# ---------------------------------------------------------------------------
# install.sh — basic contract
# ---------------------------------------------------------------------------


def test_install_script_syntax_and_permissions():
    assert subprocess.run(
        ["bash", "-n", str(INSTALL_SH)], capture_output=True
    ).returncode == 0
    assert INSTALL_SH.stat().st_mode & 0o111, "install.sh must be executable"


def test_install_help_lists_the_lifecycle_commands():
    result = _install(["--help"])
    assert result.returncode == 0
    assert "scripts/install.sh" in result.stdout
    for needle in ("--dir", "--ssh", "--git-url", "--dry-run", "--no-launcher"):
        assert needle in result.stdout, needle


def test_install_unknown_option_is_a_usage_error():
    assert _install(["--nonsense"]).returncode == 2
    assert _install(["--dir"]).returncode == 2, "missing value must be a usage error"


def test_install_refuses_to_run_as_root(tmp_path):
    env_path = _fake_id(tmp_path, "0")
    result = subprocess.run(
        ["bash", str(INSTALL_SH), "--dir", str(tmp_path / "target")],
        capture_output=True, text=True, timeout=60,
        stdin=subprocess.DEVNULL,
        env={**os.environ, "PATH": f"{env_path}{os.pathsep}{os.environ['PATH']}"},
    )
    assert result.returncode == 2
    assert "root" in result.stderr
    assert not (tmp_path / "target").exists(), "must not create anything as root"


# ---------------------------------------------------------------------------
# install.sh — never damages existing directories
# ---------------------------------------------------------------------------


def test_install_refuses_a_directory_that_is_not_whatsduo(tmp_path):
    occupied = tmp_path / "occupied"
    occupied.mkdir()
    (occupied / "notes.txt").write_text("precious\n", encoding="utf-8")

    result = _install(["--dir", str(occupied)])
    assert result.returncode == 1
    assert "not a WhatsDuo installation" in result.stderr
    assert (occupied / "notes.txt").read_text(encoding="utf-8") == "precious\n"


def test_install_dry_run_on_a_fresh_target_creates_nothing(tmp_path):
    target = tmp_path / "fresh"
    result = _install(["--dir", str(target), "--dry-run"])
    assert result.returncode == 0
    assert "git clone" in result.stdout
    assert "install-user-desktop.sh" in result.stdout, (
        "dry run must show the launcher command it would run"
    )
    assert not target.exists(), "a dry run must not clone"


def test_install_dry_run_ssh_uses_the_ssh_remote(tmp_path):
    result = _install(["--dir", str(tmp_path / "t"), "--ssh", "--dry-run"])
    assert result.returncode == 0
    assert "git@github.com:mchkhawarshahzad/WhatsDuo.git" in result.stdout


def test_install_allows_an_empty_existing_directory(tmp_path):
    empty = tmp_path / "empty"
    empty.mkdir()
    result = _install(["--dir", str(empty), "--dry-run"])
    assert result.returncode == 0
    assert "git clone" in result.stdout


# ---------------------------------------------------------------------------
# install.sh — existing installations
# ---------------------------------------------------------------------------


def test_install_detects_a_git_checkout_and_hands_off_to_update(tmp_path):
    app = _make_app_tree(tmp_path / "app", git=True)
    result = _install(["--dir", str(app), "--yes"])
    assert result.returncode == 0
    assert "UPDATE_SH_RAN" in result.stdout, (
        "install.sh must delegate to update.sh for an existing checkout"
    )
    assert (app / "whatsduo" / "__init__.py").exists(), "must not re-clone"


def test_install_non_interactive_existing_checkout_does_not_run_update(tmp_path):
    """Without --yes and without a tty we must only print the instruction."""
    app = _make_app_tree(tmp_path / "app", git=True)
    result = _install(["--dir", str(app)])
    assert result.returncode == 0
    assert "UPDATE_SH_RAN" not in result.stdout
    assert "scripts/update.sh" in result.stdout
    assert (app / "whatsduo" / "__init__.py").exists()


def test_install_sets_up_a_freshly_cloned_checkout_in_place(tmp_path):
    """`git clone … && scripts/install.sh` must finish the setup, not re-clone."""
    remote, _seed = _make_remote(tmp_path)
    checkout = tmp_path / "cloned"
    subprocess.run(["git", "clone", "-q", str(remote), str(checkout)], check=True)
    assert not (checkout / ".venv").exists(), "a fresh clone has no environment"

    result = _install(["--dir", str(checkout), "--no-system-deps"])
    assert result.returncode == 0, result.stdout + result.stderr
    assert (checkout / ".venv").is_dir(), "the environment must be created in place"
    assert "re-clone" in result.stdout or "in place" in result.stdout
    assert (checkout / "whatsduo" / "__init__.py").is_file()


def test_install_handles_a_non_git_whatsduo_installation(tmp_path):
    app = _make_app_tree(tmp_path / "app", git=False)
    result = _install(["--dir", str(app)])
    assert result.returncode == 0
    assert "not a" in result.stdout or "not a Git checkout" in result.stdout
    assert "UPDATE_SH_RAN" not in result.stdout
    assert (app / "whatsduo" / "__init__.py").exists(), "must never delete it"


def test_install_dry_run_existing_checkout_does_not_touch_it(tmp_path):
    app = _make_app_tree(tmp_path / "app", git=True)
    result = _install(["--dir", str(app), "--dry-run"])
    assert result.returncode == 0
    assert "UPDATE_SH_RAN" not in result.stdout
    assert (app / "whatsduo" / "__init__.py").exists()


def test_install_defaults_to_the_checkout_containing_it(tmp_path):
    """`git clone … && <dir>/scripts/install.sh` must target that same dir.

    This is the exact form the README documents, so the default target has to
    resolve to the checkout the script lives in — not to ~/WhatsDuo.
    """
    app = _make_app_tree(tmp_path / "checkout", git=True, venv=False)
    # Put the real installer into the fake checkout's scripts/ directory.
    (app / "scripts" / "install.sh").write_bytes(INSTALL_SH.read_bytes())

    result = _run(app / "scripts" / "install.sh", ["--dry-run", "--no-system-deps"])
    assert result.returncode == 0, result.stdout + result.stderr
    assert str(app) in result.stdout, "the default target must be this checkout"
    assert str(Path.home() / "WhatsDuo") not in result.stdout, (
        "it must not silently install somewhere else"
    )
    # A checkout with no environment is set up in place, never re-cloned.
    assert "re-clone" in result.stdout or "in place" in result.stdout
    assert "would run: git clone" not in result.stdout


def test_install_can_clone_from_a_local_remote(tmp_path):
    """End-to-end: clone a local remote, build a venv, install the launcher."""
    _remote, _seed = _make_remote(tmp_path)
    target = tmp_path / "installed"
    result = _install(
        ["--dir", str(target), "--git-url", str(_remote), "--no-system-deps"]
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert (target / "whatsduo" / "__init__.py").is_file()
    assert (target / ".venv").is_dir(), "the virtual environment must be created"
    assert "Install location" in result.stdout, "the summary must be printed"
    assert "scripts/update.sh" in result.stdout, "must say how to update later"
    assert "scripts/uninstall.sh" in result.stdout, "must say how to uninstall"


# ---------------------------------------------------------------------------
# uninstall.sh — safety
# ---------------------------------------------------------------------------


def test_uninstall_script_syntax_and_permissions():
    assert subprocess.run(
        ["bash", "-n", str(UNINSTALL_SH)], capture_output=True
    ).returncode == 0
    assert UNINSTALL_SH.stat().st_mode & 0o111, "uninstall.sh must be executable"


def test_uninstall_help_says_user_data_is_kept():
    result = _uninstall(["--help"])
    assert result.returncode == 0
    assert "--dry-run" in result.stdout
    assert "NOT deleted" in result.stdout


def test_uninstall_refuses_to_run_as_root(tmp_path):
    env_path = _fake_id(tmp_path, "0")
    app = _make_app_tree(tmp_path / "app", git=False)
    result = subprocess.run(
        ["bash", str(UNINSTALL_SH), "--dir", str(app), "--yes"],
        capture_output=True, text=True, timeout=60,
        stdin=subprocess.DEVNULL,
        env={**os.environ, "PATH": f"{env_path}{os.pathsep}{os.environ['PATH']}"},
    )
    assert result.returncode == 2
    assert app.exists(), "root must not delete anything"


def test_uninstall_refuses_root_paths(tmp_path):
    assert _uninstall(["--dir", "/"]).returncode == 1
    assert _uninstall(["--dir", os.path.expanduser("~")]).returncode == 1
    assert _uninstall(["--dir", "relative/path"]).returncode == 1


def test_uninstall_refuses_a_directory_that_is_not_whatsduo(tmp_path):
    foreign = tmp_path / "foreign"
    foreign.mkdir()
    (foreign / "file.txt").write_text("keep me\n", encoding="utf-8")
    result = _uninstall(["--dir", str(foreign), "--yes"])
    assert result.returncode == 1
    assert (foreign / "file.txt").exists()


def test_uninstall_of_a_missing_installation_is_graceful(tmp_path):
    result = _uninstall(["--dir", str(tmp_path / "absent")])
    assert result.returncode == 0
    assert "nothing to remove" in result.stdout


def test_uninstall_dry_run_removes_nothing(tmp_path):
    app = _make_app_tree(tmp_path / "app", git=False)
    result = _uninstall(["--dir", str(app), "--dry-run"])
    assert result.returncode == 0
    assert app.exists(), "a dry run must not delete the installation"


def test_uninstall_without_confirmation_on_a_non_tty_refuses(tmp_path):
    """A closed or piped stdin must never be able to confirm a deletion."""
    app = _make_app_tree(tmp_path / "app", git=False)
    result = _uninstall(["--dir", str(app)])
    assert result.returncode == 1, "must refuse instead of deleting silently"
    assert "without confirmation" in result.stderr
    assert app.exists(), "nothing may be deleted without --yes"


def test_uninstall_with_yes_removes_the_app_but_keeps_user_data(tmp_path):
    data_home = tmp_path / "xdgdata"
    config_home = tmp_path / "xdgconfig"
    (data_home / "WhatsDuo").mkdir(parents=True)
    (data_home / "WhatsDuo" / "accounts.json").write_text("[]\n", encoding="utf-8")
    (config_home).mkdir(parents=True)
    (config_home / "settings.ini").write_text("[ui]\n", encoding="utf-8")

    app = _make_app_tree(tmp_path / "app", git=False)
    env = {**os.environ, "XDG_DATA_HOME": str(data_home),
           "XDG_CONFIG_HOME": str(config_home)}

    result = subprocess.run(
        ["bash", str(UNINSTALL_SH), "--dir", str(app), "--yes"],
        capture_output=True, text=True, timeout=120,
        stdin=subprocess.DEVNULL, env=env,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert not app.exists(), "the installation must be removed"
    assert (data_home / "WhatsDuo" / "accounts.json").exists(), (
        "user data must never be deleted"
    )
    assert (config_home / "settings.ini").exists(), "settings must be kept"
    assert "remain" in result.stdout or "not deleted" in result.stdout


def test_uninstall_keep_launcher_leaves_the_helper_alone(tmp_path):
    app = _make_app_tree(tmp_path / "app", git=False)
    result = _uninstall(["--dir", str(app), "--yes", "--keep-launcher"])
    assert result.returncode == 0
    assert "Kept" in result.stdout
    assert not app.exists()


def test_uninstall_cancelled_prompt_keeps_everything(tmp_path):
    """When a tty is available, answering anything but yes keeps the app."""
    app = _make_app_tree(tmp_path / "app", git=False)
    # Simulate an interactive prompt by feeding "n" through a pty when
    # script(1) is available; otherwise skip this path.
    if not shutil.which("script"):
        return
    subprocess.run(
        ["script", "-qec",
         f"bash {UNINSTALL_SH} --dir {app}", "/dev/null"],
        input="n\n", text=True, capture_output=True, timeout=60,
        env={**os.environ, "LC_ALL": "C"},
    )
    assert app.exists(), "answering no must not delete the installation"


# ---------------------------------------------------------------------------
# notification-routing bootstrap (install/update)
# ---------------------------------------------------------------------------


def test_seed_script_bootstraps_exactly_one_rule_and_is_idempotent(tmp_path):
    """scripts/seed-notification-rule.py is the install/update bootstrap.

    It must always exit 0 (a cosmetic starter rule can never fail an
    install), print a status word the shell can switch on, and only ever add
    a rule when the document has never been seeded.
    """
    import json
    import sys

    script = REPO_ROOT / "scripts" / "seed-notification-rule.py"

    first = subprocess.run(
        [sys.executable, str(script), str(tmp_path)],
        capture_output=True, text=True, timeout=60,
    )
    assert first.returncode == 0, first.stderr
    assert first.stdout.strip() == "seeded"

    second = subprocess.run(
        [sys.executable, str(script), str(tmp_path)],
        capture_output=True, text=True, timeout=60,
    )
    assert second.returncode == 0, second.stderr
    assert second.stdout.strip() == "exists"

    document = json.loads((tmp_path / "notification-routing.json").read_text())
    assert document["seeded"] is True
    assert len(document["rules"]) == 1
    assert document["rules"][0]["id"] == "rule-default"


def test_seed_script_never_fails_on_an_unwritable_root(tmp_path):
    """A broken state directory must report `unavailable`, not raise."""
    import sys

    script = REPO_ROOT / "scripts" / "seed-notification-rule.py"
    blocked = tmp_path / "not-a-directory"
    blocked.write_text("i am a file", encoding="utf-8")

    result = subprocess.run(
        [sys.executable, str(script), str(blocked / "child")],
        capture_output=True, text=True, timeout=60,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "unavailable"


def test_install_and_update_both_run_the_routing_bootstrap():
    for name in ("install.sh", "update.sh"):
        source = (REPO_ROOT / "scripts" / name).read_text(encoding="utf-8")
        assert "seed-notification-rule.py" in source, name
        assert "Notification routing" in source, name
