#!/usr/bin/env bash
# Build a Debian/Ubuntu .deb from a source checkout.
# Usage: ./scripts/build-deb.sh [output-dir]
# Requires: dpkg-deb, python3, pip (for a clean staging install).
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
OUT="${1:-$ROOT/pkg}"
VERSION="$(python3 -c 'import sys; sys.path.insert(0, "'"$ROOT"'"); from whatsduo import __version__; print(__version__)')"
STAGE="$ROOT/pkg/stage/whatsduo_${VERSION}_all"

rm -rf "$STAGE"
mkdir -p "$STAGE/DEBIAN" \
         "$STAGE/usr/lib/python3/dist-packages" \
         "$STAGE/usr/share/applications" \
         "$STAGE/usr/share/metainfo" \
         "$STAGE/usr/share/dbus-1/services" \
         "$STAGE/usr/share/icons/hicolor/scalable/apps" \
         "$STAGE/usr/share/doc/whatsduo" \
         "$STAGE/usr/bin"

sed "s/^Version: .*/Version: ${VERSION}/" "$ROOT/packaging/deb/DEBIAN/control" > "$STAGE/DEBIAN/control"
cp -r "$ROOT/whatsduo" "$STAGE/usr/lib/python3/dist-packages/"
find "$STAGE" -type d -name '__pycache__' -prune -exec rm -rf {} +
cp "$ROOT/packaging/org.whatsduo.WhatsDuo.desktop" "$STAGE/usr/share/applications/"
cp "$ROOT/packaging/org.whatsduo.WhatsDuo.appdata.xml" "$STAGE/usr/share/metainfo/"
cp "$ROOT/packaging/org.whatsduo.WhatsDuo.service" "$STAGE/usr/share/dbus-1/services/"
cp "$ROOT/whatsduo.svg" "$STAGE/usr/share/icons/hicolor/scalable/apps/whatsduo.svg"
cp "$ROOT/README.md" "$ROOT/CHANGELOG.md" "$ROOT/LICENSE" "$STAGE/usr/share/doc/whatsduo/"
cp -r "$ROOT/docs" "$STAGE/usr/share/doc/whatsduo/"

cat > "$STAGE/usr/bin/whatsduo" <<'EOF'
#!/usr/bin/env python3
from whatsduo.app import main
raise SystemExit(main())
EOF
chmod 755 "$STAGE/usr/bin/whatsduo"

mkdir -p "$OUT"
dpkg-deb --build --root-owner-group "$STAGE" "$OUT/whatsduo_${VERSION}_all.deb"
echo "Built $OUT/whatsduo_${VERSION}_all.deb"
