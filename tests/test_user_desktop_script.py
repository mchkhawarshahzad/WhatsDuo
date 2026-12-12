"""Tests for the per-user Linux desktop launcher installer."""

import configparser
import subprocess
import sys
from pathlib import Path

from whatsduo import APP_ID

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "install-user-desktop.sh"
DESKTOP_NAME = f"{APP_ID}.desktop"


def _run(args, *, env=None):
    return subprocess.run(args, capture_output=True, text=True, env=env)


def _make_source(tmp_path, name="source"):
    source = tmp_path / name
    source.mkdir()
    (source / "whatsduo.py").write_text("# test launcher\n", encoding="utf-8")
    (source / "whatsduo.svg").write_text(
        (ROOT / "whatsduo.svg").read_text(encoding="utf-8"), encoding="utf-8"
    )
    return source


def _paths(data_dir):
    applications = data_dir / "applications"
    icons = data_dir / "icons/hicolor/scalable/apps"
    return (
        applications / DESKTOP_NAME,
        icons / "whatsduo.svg",
        icons / f"{APP_ID}.svg",
    )


def _install(source, data_dir, python=sys.executable):
    return _run(
        [
            str(SCRIPT),
            "--source-dir", str(source),
            "--python", str(python),
            "--data-dir", str(data_dir),
        ]
    )


def _read_entry(desktop_file):
    parser = configparser.ConfigParser(interpolation=None)
    parser.optionxform = str
    parser.read(desktop_file)
    return parser["Desktop Entry"]


def test_script_is_executable_and_shell_valid():
    assert SCRIPT.is_file()
    assert SCRIPT.stat().st_mode & 0o111
    result = _run(["bash", "-n", str(SCRIPT)])
    assert result.returncode == 0, result.stderr


def test_help_and_argument_validation(tmp_path):
    result = _run([str(SCRIPT), "--help"])
    assert result.returncode == 0
    assert "Usage: scripts/install-user-desktop.sh" in result.stdout
    assert "--uninstall" in result.stdout
    assert "--data-dir" in result.stdout

    missing = _run([str(SCRIPT), "--source-dir"])
    assert missing.returncode == 2
    assert "Missing value" in missing.stderr

    relative = _run(
        [str(SCRIPT), "--python", sys.executable, "--data-dir", "relative", "--dry-run"]
    )
    assert relative.returncode == 2
    assert "absolute" in relative.stderr

    missing_source = _run(
        [
            str(SCRIPT), "--source-dir", str(tmp_path / "missing"),
            "--python", sys.executable, "--data-dir", str(tmp_path / "data"),
            "--dry-run",
        ]
    )
    assert missing_source.returncode == 2
    assert "source directory" in missing_source.stderr

    source = _make_source(tmp_path)
    missing_python = _run(
        [
            str(SCRIPT), "--source-dir", str(source),
            "--python", str(tmp_path / "missing-python"),
            "--data-dir", str(tmp_path / "data"), "--dry-run",
        ]
    )
    assert missing_python.returncode == 2
    assert "Python interpreter" in missing_python.stderr


def test_dry_run_prints_entry_without_writing_files(tmp_path):
    data_dir = tmp_path / "data"
    result = _run(
        [
            str(SCRIPT), "--python", sys.executable,
            "--data-dir", str(data_dir), "--dry-run",
        ]
    )
    assert result.returncode == 0, result.stderr
    assert "Would install:" in result.stdout
    assert "Name=WhatsDuo" in result.stdout
    assert DESKTOP_NAME in result.stdout
    assert "Icon=whatsduo" in result.stdout
    assert not data_dir.exists()


def test_install_writes_matching_launcher_and_icons(tmp_path):
    source = _make_source(tmp_path, "source $ % dir")
    data_dir = tmp_path / "data dir"
    result = _install(source, data_dir)
    assert result.returncode == 0, result.stderr

    desktop_file, icon_file, alt_icon_file = _paths(data_dir)
    assert desktop_file.is_file()
    assert icon_file.is_file()
    assert alt_icon_file.is_file()
    entry = _read_entry(desktop_file)
    assert entry["Name"] == "WhatsDuo"
    assert entry["Exec"].startswith('"')
    assert entry["Icon"] == "whatsduo"
    assert entry["Terminal"] == "false"
    assert entry["StartupWMClass"] == "WhatsDuo"
    assert "\\$" in entry["Exec"]
    assert "%%" in entry["Exec"]
    assert str(sys.executable) in entry["Exec"]
    assert str(source / "whatsduo.py") in entry["Exec"].replace("\\", "").replace("%%", "%")
    assert icon_file.read_bytes() == (source / "whatsduo.svg").read_bytes()
    assert alt_icon_file.read_bytes() == (source / "whatsduo.svg").read_bytes()
    assert desktop_file.stat().st_mode & 0o777 == 0o644
    assert icon_file.stat().st_mode & 0o777 == 0o644


def test_uninstall_removes_only_known_launcher_and_icons(tmp_path):
    source = _make_source(tmp_path)
    data_dir = tmp_path / "data"
    installed = _install(source, data_dir)
    assert installed.returncode == 0, installed.stderr

    desktop_file, icon_file, alt_icon_file = _paths(data_dir)
    keep_launcher = desktop_file.parent / "keep.txt"
    keep_icon = icon_file.parent / "keep.txt"
    keep_launcher.write_text("keep\n", encoding="utf-8")
    keep_icon.write_text("keep\n", encoding="utf-8")

    result = _run([str(SCRIPT), "--data-dir", str(data_dir), "--uninstall"])
    assert result.returncode == 0, result.stderr
    assert not desktop_file.exists()
    assert not icon_file.exists()
    assert not alt_icon_file.exists()
    assert keep_launcher.read_text(encoding="utf-8") == "keep\n"
    assert keep_icon.read_text(encoding="utf-8") == "keep\n"


def test_uninstall_dry_run_does_not_remove_files(tmp_path):
    source = _make_source(tmp_path)
    data_dir = tmp_path / "data"
    installed = _install(source, data_dir)
    assert installed.returncode == 0, installed.stderr
    desktop_file, icon_file, alt_icon_file = _paths(data_dir)

    result = _run(
        [str(SCRIPT), "--data-dir", str(data_dir), "--uninstall", "--dry-run"]
    )
    assert result.returncode == 0, result.stderr
    assert "Would remove:" in result.stdout
    assert desktop_file.is_file()
    assert icon_file.is_file()
    assert alt_icon_file.is_file()
