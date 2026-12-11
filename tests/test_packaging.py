import configparser
import subprocess
import tomllib
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _version():
    with (ROOT / "pyproject.toml").open("rb") as handle:
        return tomllib.load(handle)["project"]["version"]


def test_version_is_single_sourced():
    from whatsduo import __version__

    version = _version()
    assert __version__ == version
    assert f"Version: {version}" in (ROOT / "packaging/deb/DEBIAN/control").read_text()
    assert f"Version:        {version}" in (ROOT / "packaging/whatsduo.spec").read_text()
    assert f"version: '{version}'" in (ROOT / "packaging/snapcraft.yaml").read_text()
    assert f"pkgver={version}" in (ROOT / "packaging/PKGBUILD").read_text()
    assert f'version="{version}"' in (ROOT / "packaging/org.whatsduo.WhatsDuo.appdata.xml").read_text()
    assert f"[{version}]" in (ROOT / "CHANGELOG.md").read_text()


def test_desktop_entry_is_valid():
    parser = configparser.ConfigParser()
    parser.optionxform = str
    parser.read(ROOT / "packaging/org.whatsduo.WhatsDuo.desktop")
    entry = parser["Desktop Entry"]
    assert entry["Type"] == "Application"
    assert entry["Name"] == "WhatsDuo"
    assert entry["Exec"] == "whatsduo"
    assert entry["Icon"] == "whatsduo"
    assert entry["Terminal"] == "false"
    assert "Network" in entry["Categories"]


def test_appstream_xml_is_well_formed():
    root = ET.parse(ROOT / "packaging/org.whatsduo.WhatsDuo.appdata.xml").getroot()
    assert root.tag == "component"
    assert root.findtext("id") == "org.whatsduo.WhatsDuo"
    assert root.findtext("metadata_license") == "CC0-1.0"
    assert root.findtext("project_license") == "MIT"
    assert root.find("launchable").attrib["type"] == "desktop-id"
    assert root.findtext("launchable") == "org.whatsduo.WhatsDuo.desktop"
    assert (ROOT / "packaging/org.whatsduo.WhatsDuo.desktop").is_file()
    assert root.find("releases/release").attrib["version"] == _version()


def test_autostart_template_matches_xdg_spec():
    from whatsduo.desktop.autostart import AutostartManager

    manager = AutostartManager(Path("/tmp"), exec_command="whatsduo")
    text = manager.desktop_contents()
    assert "Type=Application" in text
    assert "Exec=whatsduo" in text
    assert "X-GNOME-Autostart-enabled=true" in text


def test_build_scripts_are_shell_valid():
    for script in (ROOT / "scripts/build-deb.sh", ROOT / "packaging/AppImage/build-appimage.sh"):
        result = subprocess.run(["bash", "-n", str(script)], capture_output=True, text=True)
        assert result.returncode == 0, result.stderr


def test_required_docs_exist_and_are_linked_from_readme():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    for name in (
        "ASSESSMENT.md", "ARCHITECTURE.md", "RESTRICTIONS.md",
        "PHASE1_IMPLEMENTATION.md", "PHASE2_IMPLEMENTATION.md",
        "PHASE3_IMPLEMENTATION.md", "PHASE4_IMPLEMENTATION.md",
        "PHASE4B_IMPLEMENTATION.md", "USER_GUIDE.md", "TESTING.md",
    ):
        assert (ROOT / "docs" / name).is_file()
        assert f"docs/{name}" in readme


def test_telemetry_is_not_mentioned_as_collected():
    readme = (ROOT / "README.md").read_text(encoding="utf-8").lower()
    assert "telemetry" in readme
    assert "disabled by default" in readme


def test_restricted_features_are_documented_not_implemented():
    restrictions = (ROOT / "docs/RESTRICTIONS.md").read_text(encoding="utf-8").lower()
    for phrase in ("quick reply", "global chat search", "chat folders", "per-account proxy"):
        assert phrase in restrictions
    # No JS injection into WhatsApp Web anywhere in the app source.
    import re

    for source in (ROOT / "whatsduo").rglob("*.py"):
        text = source.read_text(encoding="utf-8")
        # Mentions in documentation (e.g. "no runJavaScript") are fine; actual
        # calls are not.
        assert not re.search(r"runJavaScript\s*\(", text), source
        assert not re.search(r"QWebEngineScript\s*\(", text), source


def test_ci_workflow_runs_tests():
    workflow = (ROOT / ".github/workflows/test.yml").read_text(encoding="utf-8")
    assert "pytest" in workflow
    assert "compileall" in workflow
    assert "cryptography" in workflow


def test_encrypted_backup_dependency_is_declared_everywhere():
    assert "cryptography" in (ROOT / "requirements.txt").read_text().lower()
    with (ROOT / "pyproject.toml").open("rb") as handle:
        deps = " ".join(tomllib.load(handle)["project"]["dependencies"]).lower()
    assert "cryptography" in deps
    assert "python3-cryptography" in (ROOT / "packaging/deb/DEBIAN/control").read_text()
    assert "python3-cryptography" in (ROOT / "packaging/whatsduo.spec").read_text()
    assert "python-cryptography" in (ROOT / "packaging/PKGBUILD").read_text()
    assert "cryptography" in (ROOT / "packaging/snapcraft.yaml").read_text()
    assert "cryptography" in (ROOT / "packaging/org.whatsduo.WhatsDuo.yml").read_text()
