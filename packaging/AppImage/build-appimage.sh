#!/usr/bin/env bash
# AppImage recipe — STARTING POINT, not yet CI-tested.
# Requires appimagetool and a Python 3 environment with the runtime deps in a venv.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
APPDIR="$ROOT/pkg/WhatsDuo.AppDir"
rm -rf "$APPDIR"
mkdir -p "$APPDIR/usr/share/applications" "$APPDIR/usr/share/dbus-1/services" "$APPDIR/usr/share/icons/hicolor/scalable/apps"

python3 -m venv "$ROOT/pkg/appimage-venv"
"$ROOT/pkg/appimage-venv/bin/pip" install -r "$ROOT/requirements.txt" "$ROOT"

cp -r "$ROOT/pkg/appimage-venv/lib/python3"*/site-packages/whatsduo "$APPDIR/usr/"
cp "$ROOT/whatsduo.svg" "$APPDIR/usr/share/icons/hicolor/scalable/apps/whatsduo.svg"
cp "$ROOT/whatsduo.svg" "$APPDIR/whatsduo.svg"
cp "$ROOT/packaging/org.whatsduo.WhatsDuo.desktop" "$APPDIR/usr/share/applications/org.whatsduo.WhatsDuo.desktop"
cp "$ROOT/packaging/org.whatsduo.WhatsDuo.desktop" "$APPDIR/org.whatsduo.WhatsDuo.desktop"
cp "$ROOT/packaging/org.whatsduo.WhatsDuo.service" "$APPDIR/usr/share/dbus-1/services/"

cat > "$APPDIR/AppRun" <<'EOF'
#!/usr/bin/env bash
HERE="$(dirname "$(readlink -f "$0")")"
export PYTHONPATH="$HERE/usr:$PYTHONPATH"
exec python3 -m whatsduo "$@"
EOF
chmod +x "$APPDIR/AppRun"

appimagetool "$APPDIR" "$ROOT/pkg/WhatsDuo-1.12.0-x86_64.AppImage"
echo "Built $ROOT/pkg/WhatsDuo-1.12.0-x86_64.AppImage"
