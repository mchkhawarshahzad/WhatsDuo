#!/usr/bin/env bash
# Remove a WhatsDuo source installation WITHOUT deleting user data.
#
# Deletes only the application checkout and the per-user desktop launcher.
# Accounts, QR logins, cookies, configuration, notification history and
# downloads live under $XDG_DATA_HOME/WhatsDuo and $XDG_CONFIG_HOME and are
# deliberately left alone — use the in-app Security & backup screen if you
# also want those gone.
set -euo pipefail

TARGET="${HOME}/WhatsDuo"
ASSUME_YES=0
DRY_RUN=0
KEEP_LAUNCHER=0

usage() {
    cat <<EOF
Usage: scripts/uninstall.sh [options]

Remove the WhatsDuo application. Your user data is NOT deleted.

Options:
  -d, --dir DIR        Installation to remove (default: \$HOME/WhatsDuo)
  -y, --yes            Do not ask for confirmation
      --keep-launcher  Leave the desktop app-menu entry in place
  -n, --dry-run        Show what would be removed, then stop
  -h, --help           Show this help

What is removed:
  * the checkout directory (default \$HOME/WhatsDuo)
  * the per-user desktop launcher and icon

What is kept:
  * ${XDG_DATA_HOME:-\$HOME/.local/share}/WhatsDuo   (accounts, QR logins,
    cookies, notification history, downloads)
  * ${XDG_CONFIG_HOME:-\$HOME/.config}               (settings and shortcuts)

Examples:
  scripts/uninstall.sh
  scripts/uninstall.sh --dir "\$HOME/apps/WhatsDuo" --dry-run
  scripts/uninstall.sh --yes
EOF
}

step() { printf '\n==> %s\n' "$*"; }
info() { printf '    %s\n' "$*"; }
ok()   { printf '    OK  %s\n' "$*"; }
warn() { printf '    !   %s\n' "$*" >&2; }
die()  { printf '\nError: %s\n' "$*" >&2; exit 1; }
usage_error() { printf 'Error: %s\n' "$*" >&2; usage >&2; exit 2; }

while [[ $# -gt 0 ]]; do
    case "$1" in
        -d|--dir)
            [[ $# -ge 2 ]] || usage_error "Missing value for $1"
            TARGET="$2"
            shift 2
            ;;
        -y|--yes) ASSUME_YES=1; shift ;;
        --keep-launcher) KEEP_LAUNCHER=1; shift ;;
        -n|--dry-run) DRY_RUN=1; shift ;;
        -h|--help) usage; exit 0 ;;
        -*) usage_error "Unknown option: $1" ;;
        *) usage_error "Unexpected argument: $1" ;;
    esac
done

if [[ "$(id -u 2>/dev/null || echo 1000)" == "0" ]]; then
    printf 'Error: do not run the uninstaller as root or with sudo.\n' >&2
    printf 'Run it as the user who installed WhatsDuo.\n' >&2
    exit 2
fi

[[ -n "$TARGET" ]] || die "Empty install path."
[[ "$TARGET" != "/" ]] || die "Refusing to operate on /. "
[[ "$TARGET" != "$HOME" ]] || die "Refusing to operate on your home directory."
[[ "$TARGET" == /* ]] || die "Install path must be absolute: $TARGET"

step "Checking $TARGET"

if [[ ! -d "$TARGET" ]]; then
    info "Not installed at $TARGET — nothing to remove."
    exit 0
fi

# Only ever delete something that is recognisably a WhatsDuo checkout.
if [[ ! -f "$TARGET/whatsduo/__init__.py" || ! -d "$TARGET/scripts" ]]; then
    die "$TARGET does not look like a WhatsDuo installation
(whatsduo/__init__.py or scripts/ is missing). Nothing was removed."
fi

TARGET="$(cd "$TARGET" && pwd)"
info "Installation: $TARGET"

# ---------------------------------------------------------------------------
# Desktop launcher (before the checkout goes, so the script is still here).
# ---------------------------------------------------------------------------
if [[ "$KEEP_LAUNCHER" -eq 1 ]]; then
    step "Desktop launcher"
    info "Kept (--keep-launcher)."
elif [[ -x "$TARGET/scripts/install-user-desktop.sh" ]]; then
    step "Removing desktop launcher"
    if [[ "$DRY_RUN" -eq 1 ]]; then
        info "would run: $TARGET/scripts/install-user-desktop.sh --uninstall --source-dir $TARGET"
    else
        "$TARGET/scripts/install-user-desktop.sh" --uninstall --source-dir "$TARGET" \
            || warn "Launcher removal reported a problem; continuing."
        ok "launcher removed"
    fi
fi

# ---------------------------------------------------------------------------
# The checkout itself.
# ---------------------------------------------------------------------------
step "Removing the application"
if [[ "$DRY_RUN" -eq 1 ]]; then
    info "would remove: $TARGET"
else
    if [[ "$ASSUME_YES" -eq 0 ]]; then
        # Never delete on a non-interactive stdin without an explicit --yes:
        # a piped or closed stdin must not be able to confirm a deletion.
        if [[ -t 0 ]]; then
            printf '    Permanently delete %s ? [y/N] ' "$TARGET"
            read -r reply || reply=""
            if [[ ! "$reply" =~ ^[Yy]([Ee][Ss])?$ ]]; then
                info "Cancelled. Nothing was removed."
                exit 0
            fi
        else
            die "Refusing to delete $TARGET without confirmation.
Re-run with --yes to confirm, or --dry-run to preview what would go.
Nothing was removed."
        fi
    fi
    rm -rf -- "$TARGET"
    ok "removed $TARGET"
fi

# ---------------------------------------------------------------------------
# Confirm user data is intact.
# ---------------------------------------------------------------------------
DATA_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/WhatsDuo"
step "Your data was not deleted"
if [[ -d "$DATA_DIR" ]]; then
    info "Accounts, QR logins, cookies, history and downloads remain in:"
    info "  $DATA_DIR"
else
    info "No data directory found at $DATA_DIR (nothing to keep)."
fi
info "Settings remain in: ${XDG_CONFIG_HOME:-$HOME/.config}"
info ""
info "To delete that data too, use the in-app Security & backup screen, or"
info "remove those directories yourself after you are sure."
