#!/usr/bin/env bash
# Install a per-user Linux launcher and icon for a WhatsDuo source checkout.
#
# Packaged installs already ship org.whatsduo.WhatsDuo.desktop and the hicolor
# SVG. A source checkout does not, so GNOME may show only the Qt Wayland app id
# and a generic dock icon. This script installs a matching desktop entry in the
# user's XDG data directory without requiring root.
set -euo pipefail
umask 022

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
APP_ID="org.whatsduo.WhatsDuo"
SOURCE_DIR=""
PYTHON=""
DATA_DIR=""
UNINSTALL=0
DRY_RUN=0

usage() {
    cat <<'EOF'
Usage: scripts/install-user-desktop.sh [options]

Install an app-menu/dock launcher and icon for a source checkout.

Options:
      --source-dir DIR   Source checkout (default: repository root)
      --python PATH      Python interpreter with WhatsDuo dependencies
                         (default: DIR/.venv/bin/python)
      --data-dir DIR     XDG data directory (default: $XDG_DATA_HOME or
                         $HOME/.local/share); must be absolute
      --uninstall        Remove the launcher and icon installed by this script
  -n, --dry-run          Print the generated entry without writing files
  -h, --help             Show this help

Examples:
  scripts/install-user-desktop.sh
  scripts/install-user-desktop.sh --source-dir '/opt/Whats Duo'
  scripts/install-user-desktop.sh --dry-run
  scripts/install-user-desktop.sh --uninstall

The desktop file is named org.whatsduo.WhatsDuo.desktop to match the app id
reported by Qt. After installing, restart WhatsDuo; log out and back in if the
GNOME Shell dock still uses a cached generic icon.
EOF
}

error() {
    printf 'Error: %s\n' "$1" >&2
    exit 2
}

while [[ $# -gt 0 ]]; do
    case "$1" in
        --source-dir)
            [[ $# -ge 2 ]] || error "Missing value for $1"
            SOURCE_DIR="$2"
            shift 2
            ;;
        --python)
            [[ $# -ge 2 ]] || error "Missing value for $1"
            PYTHON="$2"
            shift 2
            ;;
        --data-dir)
            [[ $# -ge 2 ]] || error "Missing value for $1"
            DATA_DIR="$2"
            shift 2
            ;;
        --uninstall)
            UNINSTALL=1
            shift
            ;;
        -n|--dry-run)
            DRY_RUN=1
            shift
            ;;
        -h|--help)
            usage
            exit 0
            ;;
        --)
            shift
            [[ $# -eq 0 ]] || error "Unexpected positional argument: $1"
            break
            ;;
        -*)
            error "Unknown option: $1"
            ;;
        *)
            error "Unexpected positional argument: $1"
            ;;
    esac
done

if [[ -z "$DATA_DIR" ]]; then
    if [[ -n "${XDG_DATA_HOME:-}" ]]; then
        DATA_DIR="$XDG_DATA_HOME"
    elif [[ -n "${HOME:-}" ]]; then
        DATA_DIR="$HOME/.local/share"
    else
        error "Set XDG_DATA_HOME, HOME, or pass --data-dir"
    fi
fi
if [[ "$DATA_DIR" != /* ]]; then
    error "data directory must be absolute: $DATA_DIR"
fi

APP_DIR="$DATA_DIR/applications"
ICON_DIR="$DATA_DIR/icons/hicolor/scalable/apps"
DESKTOP_FILE="$APP_DIR/$APP_ID.desktop"
ICON_FILE="$ICON_DIR/whatsduo.svg"
ALT_ICON_FILE="$ICON_DIR/$APP_ID.svg"

refresh_caches() {
    if command -v update-desktop-database >/dev/null 2>&1; then
        update-desktop-database "$APP_DIR" >/dev/null 2>&1 \
            || printf 'Warning: could not refresh the desktop database\n' >&2
    fi
    if command -v gtk-update-icon-cache >/dev/null 2>&1; then
        gtk-update-icon-cache -f -t "$DATA_DIR/icons/hicolor" >/dev/null 2>&1 \
            || printf 'Warning: could not refresh the hicolor icon cache\n' >&2
    fi
}

if [[ "$UNINSTALL" -eq 1 ]]; then
    if [[ "$DRY_RUN" -eq 1 ]]; then
        printf 'Would remove:\n  %s\n  %s\n  %s\n' \
            "$DESKTOP_FILE" "$ICON_FILE" "$ALT_ICON_FILE"
        exit 0
    fi
    rm -f "$DESKTOP_FILE" "$ICON_FILE" "$ALT_ICON_FILE"
    refresh_caches
    printf 'Removed WhatsDuo user launcher and icons.\n'
    exit 0
fi

if [[ -z "$SOURCE_DIR" ]]; then
    SOURCE_DIR="$ROOT"
fi
SOURCE_DIR="$(cd "$SOURCE_DIR" 2>/dev/null && pwd)" \
    || error "source directory does not exist: $SOURCE_DIR"

if [[ -z "$PYTHON" ]]; then
    PYTHON="$SOURCE_DIR/.venv/bin/python"
fi
if [[ "$PYTHON" == */* ]]; then
    python_dir="$(cd "$(dirname "$PYTHON")" 2>/dev/null && pwd)" \
        || error "Python directory does not exist: $(dirname "$PYTHON")"
    PYTHON="$python_dir/$(basename "$PYTHON")"
else
    resolved="$(command -v "$PYTHON" || true)"
    [[ -n "$resolved" ]] || error "Python interpreter not found: $PYTHON"
    PYTHON="$resolved"
    if [[ "$PYTHON" != /* ]]; then
        python_dir="$(cd "$(dirname "$PYTHON")" 2>/dev/null && pwd)" \
            || error "Python directory does not exist: $(dirname "$PYTHON")"
        PYTHON="$python_dir/$(basename "$PYTHON")"
    fi
fi
[[ -x "$PYTHON" ]] || error "Python interpreter is not executable: $PYTHON"

LAUNCHER="$SOURCE_DIR/whatsduo.py"
SVG="$SOURCE_DIR/whatsduo.svg"
[[ -f "$LAUNCHER" ]] || error "Missing launcher script: $LAUNCHER"
[[ -f "$SVG" ]] || error "Missing application icon: $SVG"

# Desktop entries are line-based: reject newlines rather than allow injection.
for path in "$PYTHON" "$LAUNCHER" "$SOURCE_DIR" "$DATA_DIR"; do
    if [[ "$path" == *$'\n'* ]]; then
        error "paths must not contain newlines"
    fi
done

# Quote one argument for the freedesktop Exec field. In addition to shell-like
# characters, a literal percent must be doubled to avoid field-code parsing.
desktop_quote() {
    local value="$1"
    value=${value//\\/\\\\}
    value=${value//\"/\\\"}
    value=${value//\$/\\\$}
    value=${value//\`/\\\`}
    value=${value//%/%%}
    printf '"%s"' "$value"
}

generate_desktop() {
    printf '[Desktop Entry]\n'
    printf 'Type=Application\n'
    printf 'Version=1.0\n'
    printf 'Name=WhatsDuo\n'
    printf 'GenericName=Messaging Workspace\n'
    printf 'Comment=Lightweight, privacy-focused multi-account WhatsApp Web client\n'
    printf 'Exec=%s %s\n' "$(desktop_quote "$PYTHON")" "$(desktop_quote "$LAUNCHER")"
    printf 'Icon=whatsduo\n'
    printf 'Terminal=false\n'
    printf 'Categories=Network;InstantMessaging;\n'
    printf 'Keywords=chat;messaging;whatsapp;\n'
    printf 'StartupNotify=true\n'
    printf 'StartupWMClass=WhatsDuo\n'
    printf 'X-GNOME-UsesNotifications=true\n'
    printf 'X-KDE-Notifications=true\n'
}

if [[ "$DRY_RUN" -eq 1 ]]; then
    printf 'Would install:\n  %s\n  %s\n  %s\n\n' \
        "$DESKTOP_FILE" "$ICON_FILE" "$ALT_ICON_FILE"
    generate_desktop
    exit 0
fi

mkdir -p "$APP_DIR" "$ICON_DIR"
tmp_desktop="$(mktemp "${APP_DIR}/.whatsduo-desktop.XXXXXX")"
generate_desktop > "$tmp_desktop"
chmod 644 "$tmp_desktop"
mv -f "$tmp_desktop" "$DESKTOP_FILE"
cp "$SVG" "$ICON_FILE"
cp "$SVG" "$ALT_ICON_FILE"
chmod 644 "$ICON_FILE" "$ALT_ICON_FILE"
refresh_caches

printf 'Installed WhatsDuo user launcher:\n  %s\n  %s\n  %s\n' \
    "$DESKTOP_FILE" "$ICON_FILE" "$ALT_ICON_FILE"
printf 'Restart WhatsDuo; log out and back in if the dock keeps a cached generic icon.\n'
