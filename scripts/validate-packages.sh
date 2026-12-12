#!/usr/bin/env bash
# Validate Linux packaging metadata, signed ecosystem examples and the DEB.
# Optional tools (rpmspec, PyYAML) enable extra checks when available.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
PY="${PYTHON:-python3}"
OUT="${1:-$ROOT/pkg/validation}"
VERSION="$("$PY" -c 'import sys; sys.path.insert(0, "."); from whatsduo import __version__; print(__version__)')"

echo "== Python and shell syntax =="
"$PY" -m compileall -q whatsduo scripts
"$PY" -m py_compile packaging/rpm/whatsduo-wrapper
for script in scripts/*.sh packaging/AppImage/build-appimage.sh; do
  bash -n "$script"
done
bash -n packaging/PKGBUILD

echo "== Signed ecosystem examples =="
"$PY" scripts/verify-ecosystem.py

echo "== Metadata consistency =="
"$PY" - <<'PY'
import configparser
import pathlib
import re
import sys
import tomllib
import xml.etree.ElementTree as ET

root = pathlib.Path(".")
version = pathlib.Path("whatsduo/__init__.py").read_text()
version = re.search(r'__version__ = "([^"]+)"', version).group(1)
with (root / "pyproject.toml").open("rb") as handle:
    assert tomllib.load(handle)["project"]["version"] == version
for path, needle in (
    ("packaging/deb/DEBIAN/control", f"Version: {version}"),
    ("packaging/whatsduo.spec", f"Version:        {version}"),
    ("packaging/PKGBUILD", f"pkgver={version}"),
    ("packaging/snapcraft.yaml", f"version: '{version}'"),
    ("packaging/AppImage/build-appimage.sh", f"WhatsDuo-{version}-x86_64.AppImage"),
    ("CHANGELOG.md", f"[{version}]"),
):
    assert needle in (root / path).read_text(), (path, needle)
appstream = ET.parse(root / "packaging/org.whatsduo.WhatsDuo.appdata.xml").getroot()
assert appstream.find("releases/release").attrib["version"] == version
parser = configparser.ConfigParser()
parser.optionxform = str
parser.read(root / "packaging/org.whatsduo.WhatsDuo.desktop")
assert parser["Desktop Entry"]["Exec"] == "whatsduo"
service = (root / "packaging/org.whatsduo.WhatsDuo.service").read_text()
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
    assert "org.whatsduo.WhatsDuo.service" in (root / path).read_text(), path
print("metadata OK")
PY

if "$PY" -c 'import yaml' >/dev/null 2>&1; then
  echo "== YAML recipes parse =="
  "$PY" - <<'PY'
import pathlib, yaml
for path in ("packaging/snapcraft.yaml", "packaging/org.whatsduo.WhatsDuo.yml"):
    with open(path, encoding="utf-8") as handle:
        value = yaml.safe_load(handle)
    assert isinstance(value, dict), path
    print(path, "OK")
PY
else
  echo "PyYAML unavailable; skipping YAML parse checks"
fi

if command -v rpmspec >/dev/null 2>&1; then
  echo "== RPM spec parse =="
  rpmspec -P packaging/whatsduo.spec >/dev/null
else
  echo "rpmspec unavailable; skipping RPM spec parse"
fi

echo "== DEB build =="
rm -rf "$OUT"
mkdir -p "$OUT"
./scripts/build-deb.sh "$OUT" >/dev/null
DEB="$OUT/whatsduo_${VERSION}_all.deb"
test -f "$DEB"
test "$(dpkg-deb -f "$DEB" Version)" = "$VERSION"
DEB_LIST="$(dpkg-deb -c "$DEB")"
grep -q "usr/share/dbus-1/services/org.whatsduo.WhatsDuo.service" <<< "$DEB_LIST"
if grep -q '__pycache__' <<< "$DEB_LIST"; then
  echo "DEB contains __pycache__" >&2
  exit 1
fi
echo "Packaging validation passed: $DEB"
