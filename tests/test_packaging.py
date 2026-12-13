import configparser
import subprocess
import tomllib
import xml.etree.ElementTree as ET
from pathlib import Path

from whatsduo import APP_ID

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
    desktop_path = ROOT / "packaging" / f"{APP_ID}.desktop"
    assert desktop_path.is_file()
    parser = configparser.ConfigParser()
    parser.optionxform = str
    parser.read(desktop_path)
    entry = parser["Desktop Entry"]
    assert entry["Type"] == "Application"
    assert entry["Name"] == "WhatsDuo"
    assert entry["Exec"] == "whatsduo"
    assert entry["Icon"] == "whatsduo"
    assert entry["Terminal"] == "false"
    assert entry["StartupWMClass"] == "whatsduo"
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
    for script in (
        ROOT / "scripts/build-deb.sh",
        ROOT / "scripts/validate-packages.sh",
        ROOT / "scripts/update-over-ssh.sh",
        ROOT / "scripts/install-user-desktop.sh",
        ROOT / "packaging/AppImage/build-appimage.sh",
    ):
        result = subprocess.run(["bash", "-n", str(script)], capture_output=True, text=True)
        assert result.returncode == 0, result.stderr


def test_required_docs_exist_and_are_linked_from_readme():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    for name in (
        "ASSESSMENT.md", "ARCHITECTURE.md", "RESTRICTIONS.md",
        "PHASE1_IMPLEMENTATION.md", "PHASE2_IMPLEMENTATION.md",
        "PHASE3_IMPLEMENTATION.md", "PHASE4_IMPLEMENTATION.md",
        "PHASE4B_IMPLEMENTATION.md", "PHASE5_IMPLEMENTATION.md",
        "PHASE6_IMPLEMENTATION.md", "PHASE7_IMPLEMENTATION.md",
        "PHASE8_IMPLEMENTATION.md", "PHASE9_IMPLEMENTATION.md",
        "PHASE10_IMPLEMENTATION.md", "USER_GUIDE.md", "TESTING.md",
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


def test_dbus_activation_file_is_real_and_installed_by_every_recipe():
    service = (ROOT / "packaging/org.whatsduo.WhatsDuo.service").read_text()
    assert "[D-BUS Service]" in service
    assert "Name=org.whatsduo.WhatsDuo" in service
    assert "Exec=/usr/bin/whatsduo" in service
    for path in (
        "scripts/build-deb.sh",
        "packaging/whatsduo.spec",
        "packaging/PKGBUILD",
        "packaging/snapcraft.yaml",
        "packaging/org.whatsduo.WhatsDuo.yml",
        "packaging/AppImage/build-appimage.sh",
    ):
        assert "org.whatsduo.WhatsDuo.service" in (ROOT / path).read_text(), path


def test_phase5_validation_scripts_and_workflow_exist():
    for path in (
        "scripts/validate-packages.sh",
        "scripts/verify-ecosystem.py",
        "scripts/sign-package.py",
        "scripts/sign-release.py",
        "scripts/generate-ed25519-key.py",
        "scripts/update-over-ssh.sh",
        "scripts/install-user-desktop.sh",
        "scripts/verify-health-report.py",
        "scripts/verify-data-lifecycle.py",
        "scripts/verify-session-integrity.py",
        "scripts/verify-config-conformance.py",
        ".github/workflows/packages.yml",
    ):
        assert (ROOT / path).is_file(), path
    workflow = (ROOT / ".github/workflows/packages.yml").read_text()
    assert "validate-packages.sh" in workflow
    assert "upload-artifact" in workflow
    assert "PyYAML" in workflow
    assert "rpm" in workflow


def test_bundled_signed_examples_verify_with_current_version():
    from whatsduo import __version__
    from whatsduo.core.ecosystem import decode_bundled_package
    from whatsduo.core.releases import verify_signed_release
    from whatsduo.core.signed_packages import load_signed_package
    from whatsduo.ecosystem.keys import (
        EXAMPLE_PLUGIN_PACKAGES, EXAMPLE_SIGNED_RELEASE,
        TRUSTED_PLUGIN_KEYS, TRUSTED_RELEASE_KEYS,
    )

    for value in EXAMPLE_PLUGIN_PACKAGES:
        package = load_signed_package(
            decode_bundled_package(value), TRUSTED_PLUGIN_KEYS, __version__
        )
        assert package.manifest.kind in ("panel", "theme")
    result = verify_signed_release(
        EXAMPLE_SIGNED_RELEASE, TRUSTED_RELEASE_KEYS, __version__
    )
    assert result.signature_verified is True
    assert result.latest_version == __version__


def test_rpm_spec_installs_and_owns_dbus_service():
    spec = (ROOT / "packaging/whatsduo.spec").read_text()
    install_section = spec.split("%install", 1)[1].split("%files", 1)[0]
    files_section = spec.split("%files", 1)[1].split("%changelog", 1)[0]
    assert "install -Dm644 packaging/org.whatsduo.WhatsDuo.service" in install_section
    assert "%{_datadir}/dbus-1/services/org.whatsduo.WhatsDuo.service" in files_section
    # A previous bad patch left a bare macro line in %install; guard against it.
    assert "\n%{_datadir}/dbus-1/services/org.whatsduo.WhatsDuo.service\n" not in install_section


def test_phase7_health_report_cli_is_qt_free_and_documented():
    cli = (ROOT / "scripts/verify-health-report.py").read_text(encoding="utf-8")
    assert "PyQt6" not in cli
    assert "validate_health_report" in cli
    assert "validate_health_report_markdown" in cli
    assert (ROOT / "docs/PHASE7_IMPLEMENTATION.md").is_file()
    workflow = (ROOT / ".github/workflows/test.yml").read_text(encoding="utf-8")
    assert "verify-health-report.py" in workflow
    assert "docs/PHASE7_IMPLEMENTATION.md" in (ROOT / "README.md").read_text(encoding="utf-8")


def test_phase8_data_lifecycle_cli_is_qt_free_and_documented():
    cli = (ROOT / "scripts/verify-data-lifecycle.py").read_text(encoding="utf-8")
    assert "PyQt6" not in cli
    assert "validate_data_lifecycle_report" in cli
    assert "validate_data_lifecycle_markdown" in cli
    assert "--apply" in cli
    assert (ROOT / "docs/PHASE8_IMPLEMENTATION.md").is_file()
    workflow = (ROOT / ".github/workflows/test.yml").read_text(encoding="utf-8")
    assert "verify-data-lifecycle.py" in workflow
    assert "docs/PHASE8_IMPLEMENTATION.md" in (ROOT / "README.md").read_text(encoding="utf-8")


def test_phase10_config_conformance_cli_is_qt_free_and_documented():
    cli = (ROOT / "scripts/verify-config-conformance.py").read_text(encoding="utf-8")
    assert "PyQt6" not in cli
    assert "validate_config_conformance_report" in cli
    assert "validate_config_conformance_markdown" in cli
    assert "--apply" in cli
    assert (ROOT / "docs/PHASE10_IMPLEMENTATION.md").is_file()
    workflow = (ROOT / ".github/workflows/test.yml").read_text(encoding="utf-8")
    assert "verify-config-conformance.py" in workflow
    assert "docs/PHASE10_IMPLEMENTATION.md" in (ROOT / "README.md").read_text(encoding="utf-8")
