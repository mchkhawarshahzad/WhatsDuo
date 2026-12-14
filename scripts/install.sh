#!/usr/bin/env bash
# Friendly per-user installer for WhatsDuo on Linux.
#
# Installs into a per-user directory (default ~/WhatsDuo), builds a Python
# virtual environment, installs the desktop launcher, and refuses to run as
# root. It never touches existing user data: accounts, QR logins, cookies,
# configuration and downloads live under $XDG_DATA_HOME/WhatsDuo and
# $XDG_CONFIG_HOME, never inside the checkout being installed here.
#
# If the target already contains a WhatsDuo checkout, this script hands off to
# scripts/update.sh instead of cloning over it.
set -euo pipefail

REPO_HTTPS="https://github.com/mchkhawarshahzad/WhatsDuo.git"
REPO_SSH="git@github.com:mchkhawarshahzad/WhatsDuo.git"
APP_ID="org.whatsduo.WhatsDuo"

TARGET=""
TARGET_SET=0
USE_SSH=0
ASSUME_YES=0
SKIP_SYSTEM_DEPS=0
SKIP_LAUNCHER=0
DRY_RUN=0
GIT_URL=""        # optional explicit clone source (mirror, local, air-gapped)
OS_RELEASE_FILE="${WHATSDUO_OS_RELEASE:-/etc/os-release}"

# Libraries QtWebEngine needs from the distribution. These are *reported*,
# not auto-installed: several were renamed in recent releases (for example
# libasound2 -> libasound2t64, libcups2 -> libcups2t64), and guessing at
# release-dependent package names would break installs on the versions we
# cannot test. The exact command for the detected family is printed instead.
QT_LIBS=(
    libnss3.so libnspr4.so libxkbcommon.so libXcomposite.so libXdamage.so
    libXfixes.so libXrandr.so libgbm.so libasound.so libatk-bridge-2.0.so.0
    libcups.so.2 libdrm.so libgtk-3.so.0
)

usage() {
    cat <<EOF
Usage: scripts/install.sh [options]

Install WhatsDuo for the current user (never as root).

Options:
  -d, --dir DIR        Install location (default: the checkout containing
                       this script, or \$HOME/WhatsDuo if run standalone)
      --ssh            Clone over SSH instead of HTTPS
      --git-url URL    Clone from this URL instead (mirror, local repo or
                       air-gapped source). Overrides --ssh.
  -y, --yes            Non-interactive: install missing prerequisites without
                       prompting, and update an existing checkout in place
      --no-system-deps Never invoke apt/dnf/pacman; only report what is missing
      --no-launcher    Skip the desktop app-menu launcher
  -n, --dry-run        Print every step without changing anything
  -h, --help           Show this help

What it does:
  1. Refuses to run as root/sudo.
  2. Detects your distribution from /etc/os-release.
  3. Checks git, python3 and virtual-environment support, and offers to
     install any that are missing through your package manager.
  4. Clones the repository, or — if a checkout already exists there —
     hands off to scripts/update.sh rather than cloning over it.
  5. Creates .venv and installs requirements.txt.
  6. Installs the per-user desktop launcher.

Your accounts, QR logins, cookies, configuration and downloads are stored
outside the checkout and are never modified by this script.

Examples:
  scripts/install.sh
  scripts/install.sh --ssh
  scripts/install.sh --dir "\$HOME/apps/WhatsDuo" --yes
  scripts/install.sh --dry-run
  scripts/install.sh --git-url "/media/usb/WhatsDuo.git"
EOF
}

step() { printf '\n==> %s\n' "$*"; }
info() { printf '    %s\n' "$*"; }
ok()   { printf '    OK  %s\n' "$*"; }
warn() { printf '    !   %s\n' "$*" >&2; }
die()  { printf '\nError: %s\n' "$*" >&2; exit 1; }
usage_error() { printf 'Error: %s\n' "$*" >&2; usage >&2; exit 2; }

confirm() {
    # $1 = question. Returns 0 for yes.
    if [[ "$ASSUME_YES" -eq 1 ]]; then
        return 0
    fi
    if [[ ! -t 0 ]]; then
        return 1
    fi
    local reply=""
    printf '    %s [y/N] ' "$1"
    read -r reply || return 1
    [[ "$reply" =~ ^[Yy]([Ee][Ss])?$ ]]
}

while [[ $# -gt 0 ]]; do
    case "$1" in
        -d|--dir)
            [[ $# -ge 2 ]] || usage_error "Missing value for $1"
            TARGET="$2"
            TARGET_SET=1
            shift 2
            ;;
        --ssh) USE_SSH=1; shift ;;
        --git-url)
            [[ $# -ge 2 ]] || usage_error "Missing value for $1"
            GIT_URL="$2"
            shift 2
            ;;
        -y|--yes) ASSUME_YES=1; shift ;;
        --no-system-deps) SKIP_SYSTEM_DEPS=1; shift ;;
        --no-launcher) SKIP_LAUNCHER=1; shift ;;
        -n|--dry-run) DRY_RUN=1; shift ;;
        -h|--help) usage; exit 0 ;;
        -*) usage_error "Unknown option: $1" ;;
        *) usage_error "Unexpected argument: $1" ;;
    esac
done

# Default target: the checkout containing this script when there is one, so
# `git clone <url> <dir> && <dir>/scripts/install.sh` always installs in
# place; otherwise the usual ~/WhatsDuo.
if [[ "$TARGET_SET" -eq 0 ]]; then
    SELF_PARENT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." 2>/dev/null && pwd)" || SELF_PARENT=""
    if [[ -n "$SELF_PARENT" && -f "$SELF_PARENT/whatsduo/__init__.py" ]]; then
        TARGET="$SELF_PARENT"
    else
        TARGET="${HOME}/WhatsDuo"
    fi
fi

# ---------------------------------------------------------------------------
# 1. Never run as root.
# ---------------------------------------------------------------------------
# `id -u` reports the effective user id in every normal case (including under
# sudo), and keeps this guard testable.
if [[ "$(id -u 2>/dev/null || echo 1000)" == "0" ]]; then
    printf 'Error: do not run this installer as root or with sudo.\n' >&2
    printf 'WhatsDuo installs per-user into %s, and running the install as\n' "$TARGET" >&2
    printf 'root would create root-owned files in your home directory.\n' >&2
    printf 'Re-run without sudo:  %s\n' "$0 $*" >&2
    exit 2
fi
if [[ -n "${SUDO_USER:-}" ]]; then
    printf 'Error: SUDO_USER is set; run this installer directly as yourself,\n' >&2
    printf 'not through sudo. Nothing was changed.\n' >&2
    exit 2
fi

# ---------------------------------------------------------------------------
# 2. Detect the distribution.
# ---------------------------------------------------------------------------
detect_family() {
    local id="" id_like=""
    if [[ -r "$OS_RELEASE_FILE" ]]; then
        # Sourced in a subshell so os-release cannot clobber our variables.
        id="$(. "$OS_RELEASE_FILE" 2>/dev/null; printf '%s' "${ID:-}")"
        id_like="$(. "$OS_RELEASE_FILE" 2>/dev/null; printf '%s' "${ID_LIKE:-}")"
    fi
    local hay=" ${id} ${id_like} "
    if [[ "$hay" == *" debian "* || "$hay" == *" ubuntu "* ]]; then
        printf 'debian'
    elif [[ "$hay" == *" fedora "* || "$hay" == *" rhel "* || "$hay" == *" centos "* || "$hay" == *" amzn "* ]]; then
        printf 'rpm'
    elif [[ "$hay" == *" arch "* || "$hay" == *" manjaro "* ]]; then
        printf 'arch'
    else
        printf 'unknown'
    fi
}

PRETTY=""
if [[ -r "$OS_RELEASE_FILE" ]]; then
    PRETTY="$(. "$OS_RELEASE_FILE" 2>/dev/null; printf '%s' "${PRETTY_NAME:-}")"
fi
FAMILY="$(detect_family)"

step "Detecting your system"
if [[ -n "$PRETTY" ]]; then
    info "Distribution: $PRETTY"
else
    info "Distribution: could not read $OS_RELEASE_FILE"
fi
case "$FAMILY" in
    debian) info "Package manager: apt (Debian/Ubuntu family)" ;;
    rpm) info "Package manager: dnf (Fedora/RHEL family)" ;;
    arch) info "Package manager: pacman (Arch family)" ;;
    *) info "Package manager: unknown — prerequisite checks are report-only" ;;
esac

# ---------------------------------------------------------------------------
# 3. Required prerequisites.
# ---------------------------------------------------------------------------
command_exists() { command -v "$1" >/dev/null 2>&1; }

MISSING_PKGS=()
NEEDS_PIP_INSTALL=0

check_git() {
    if command_exists git; then
        ok "git $(git --version 2>/dev/null | awk '{print $3}')"
        return 0
    fi
    warn "git is not installed"
    case "$FAMILY" in
        debian) MISSING_PKGS+=("git") ;;
        rpm) MISSING_PKGS+=("git") ;;
        arch) MISSING_PKGS+=("git") ;;
        *) die "git is required. Install it with your package manager and re-run." ;;
    esac
    NEEDS_PIP_INSTALL=1
}

check_python() {
    if command_exists python3; then
        ok "python3 $(python3 -c 'import sys; print(".".join(map(str, sys.version_info[:3])))' 2>/dev/null || echo '?')"
    else
        warn "python3 is not installed"
        case "$FAMILY" in
            debian) MISSING_PKGS+=("python3") ;;
            rpm) MISSING_PKGS+=("python3") ;;
            arch) MISSING_PKGS+=("python") ;;
            *) die "python3 is required. Install it with your package manager and re-run." ;;
        esac
        NEEDS_PIP_INSTALL=1
        return 0
    fi
    # `python3 -m venv` needs python3-venv on Debian/Ubuntu; elsewhere it
    # ships with the interpreter.
    if ! python3 -c 'import venv, ensurepip' >/dev/null 2>&1; then
        warn "python3 cannot create virtual environments (venv/ensurepip missing)"
        if [[ "$FAMILY" == "debian" ]]; then
            MISSING_PKGS+=("python3-venv")
            NEEDS_PIP_INSTALL=1
        else
            die "python3-venv (or your distribution's equivalent) is required."
        fi
    else
        ok "virtual environment support"
    fi
}

step "Checking required prerequisites"
check_git
check_python

if [[ ${#MISSING_PKGS[@]} -gt 0 ]]; then
    step "Installing missing prerequisites"
    info "Packages: ${MISSING_PKGS[*]}"
    if [[ "$SKIP_SYSTEM_DEPS" -eq 1 ]]; then
        warn "--no-system-deps given; install them yourself, then re-run:"
        case "$FAMILY" in
            debian) info "sudo apt-get install -y ${MISSING_PKGS[*]}" ;;
            rpm) info "sudo dnf install -y ${MISSING_PKGS[*]}" ;;
            arch) info "sudo pacman -S --needed ${MISSING_PKGS[*]}" ;;
        esac
        die "Missing prerequisites were not installed."
    fi
    if [[ "$DRY_RUN" -eq 1 ]]; then
        case "$FAMILY" in
            debian) info "would run: sudo apt-get install -y ${MISSING_PKGS[*]}" ;;
            rpm) info "would run: sudo dnf install -y ${MISSING_PKGS[*]}" ;;
            arch) info "would run: sudo pacman -S --needed ${MISSING_PKGS[*]}" ;;
        esac
    else
        if ! command_exists sudo; then
            die "sudo is not available. Install these packages yourself: ${MISSING_PKGS[*]}"
        fi
        if ! confirm "Install ${MISSING_PKGS[*]} with your package manager?"; then
            die "Required prerequisites are missing: ${MISSING_PKGS[*]}
Re-run with --yes to install them, or install them yourself first."
        fi
        case "$FAMILY" in
            debian)
                sudo apt-get update || warn "apt-get update failed; trying anyway"
                sudo apt-get install -y "${MISSING_PKGS[@]}" ;;
            rpm) sudo dnf install -y "${MISSING_PKGS[@]}" ;;
            arch) sudo pacman -S --needed --noconfirm "${MISSING_PKGS[@]}" ;;
            *) die "No known package manager for this distribution." ;;
        esac
        ok "prerequisites installed"
    fi
fi

# Non-fatal advisory for the QtWebEngine runtime libraries.
report_qt_libs() {
    command_exists ldconfig || return 0
    local db missing=()
    db="$(ldconfig -p 2>/dev/null || true)"
    [[ -n "$db" ]] || return 0
    local lib
    for lib in "${QT_LIBS[@]}"; do
        if ! grep -qF "$lib" <<<"$db"; then
            missing+=("$lib")
        fi
    done
    if [[ ${#missing[@]} -gt 0 ]]; then
        step "QtWebEngine system libraries"
        warn "Not found: ${missing[*]}"
        info "WhatsDuo's chat views may fail to start without them."
        info "Package names differ between releases, so they are not installed"
        info "automatically. Install them with, for example:"
        case "$FAMILY" in
            debian) info "  sudo apt-get install -y libnss3 libnspr4 libxkbcommon0 libxcomposite1 libxdamage1 libxfixes3 libxrandr2 libgbm1 libdrm2 libatk-bridge2.0-0 libgtk-3-0 libasound2t64 libcups2t64" ;;
            rpm) info "  sudo dnf install -y nss nspr libxkbcommon libXcomposite libXdamage libXfixes libXrandr mesa-libgbm alsa-lib at-spi2-atk cups-libs libdrm gtk3" ;;
            arch) info "  sudo pacman -S --needed nss nspr libxkbcommon libxcomposite libxdamage libxfixes libxrandr mesa libalsa at-spi2-atk cups libdrm gtk3" ;;
        esac
    fi
}

step "Checking QtWebEngine runtime libraries"
report_qt_libs

# ---------------------------------------------------------------------------
# 4. The checkout: clone, or hand off to update.sh.
# ---------------------------------------------------------------------------
step "Preparing $TARGET"

if [[ -e "$TARGET" && ! -d "$TARGET" ]]; then
    die "$TARGET exists but is not a directory. Nothing was changed."
fi

EXISTING=0
NOT_GIT=0
if [[ -d "$TARGET" && -n "$(ls -A "$TARGET" 2>/dev/null)" ]]; then
    if [[ ! -f "$TARGET/whatsduo/__init__.py" ]]; then
        die "$TARGET already exists and is not a WhatsDuo installation.
Refusing to write into it, in case it holds your files. Nothing was changed.
Choose another location with --dir, or move the directory aside."
    elif git -C "$TARGET" rev-parse --is-inside-work-tree >/dev/null 2>&1; then
        EXISTING=1
    else
        NOT_GIT=1
    fi
fi

CLONE_URL="$REPO_HTTPS"
[[ "$USE_SSH" -eq 1 ]] && CLONE_URL="$REPO_SSH"
[[ -n "$GIT_URL" ]] && CLONE_URL="$GIT_URL"

if [[ "$NOT_GIT" -eq 1 ]]; then
    info "An existing WhatsDuo installation is already here, but it is not a"
    info "Git checkout, so scripts/update.sh cannot fast-forward it."
    info "Nothing was changed. To replace it with a Git checkout, move it"
    info "aside first (nothing is deleted) and re-run:"
    info "  mv \"$TARGET\" \"$TARGET.previous\""
    info "  scripts/install.sh --dir \"$TARGET\""
    info "Your accounts and settings live outside $TARGET and are unaffected."
    exit 0
fi

NEEDS_CLONE=1

if [[ "$EXISTING" -eq 1 && ! -x "$TARGET/.venv/bin/python" ]]; then
    # A checkout with no working environment: `git clone … && scripts/install.sh`
    # lands here. Finish the setup in place instead of re-cloning or deferring.
    NEEDS_CLONE=0
    step "Completing an existing checkout"
    info "A WhatsDuo checkout is already here but has no virtual environment."
    info "Setting it up in place — nothing will be re-cloned."
fi

if [[ "$EXISTING" -eq 1 && "$NEEDS_CLONE" -eq 1 ]]; then
    info "An existing WhatsDuo checkout is already here."
    if [[ ! -f "$TARGET/scripts/update.sh" ]]; then
        info "It is too old to have scripts/update.sh."
        info "Update it from inside the checkout with:"
        info "  git -C \"$TARGET\" pull --ff-only"
        exit 0
    fi
    if [[ "$DRY_RUN" -eq 1 ]]; then
        info "would run: $TARGET/scripts/update.sh"
        exit 0
    fi
    UPDATE_ARGS=()
    [[ -n "$GIT_URL" ]] && UPDATE_ARGS+=(--git-url "$GIT_URL")
    if [[ "$ASSUME_YES" -eq 1 ]]; then
        info "Updating the existing installation instead of re-cloning."
        exec "$TARGET/scripts/update.sh" ${UPDATE_ARGS[@]+"${UPDATE_ARGS[@]}"}
    fi
    if [[ -t 0 ]] && confirm "Update the existing installation instead of re-cloning?"; then
        info "Updating the existing installation."
        exec "$TARGET/scripts/update.sh" ${UPDATE_ARGS[@]+"${UPDATE_ARGS[@]}"}
    fi
    info "Existing installation left untouched."
    info "To update it, run:  $TARGET/scripts/update.sh"
    exit 0
fi

if [[ "$NEEDS_CLONE" -eq 0 ]]; then
    : # already in place
elif [[ "$DRY_RUN" -eq 1 ]]; then
    info "would run: git clone $CLONE_URL $TARGET"
else
    if ! command_exists git; then
        die "git is required to clone the repository."
    fi
    mkdir -p "$(dirname "$TARGET")"
    info "Cloning $CLONE_URL"
    git clone "$CLONE_URL" "$TARGET" || die "git clone failed. Nothing else was changed."
    ok "cloned into $TARGET"
fi

# ---------------------------------------------------------------------------
# 5. Virtual environment and Python dependencies.
# ---------------------------------------------------------------------------
step "Installing Python dependencies"
if [[ "$DRY_RUN" -eq 1 ]]; then
    [[ -d "$TARGET/.venv" ]] || info "would run: python3 -m venv $TARGET/.venv"
    info "would run: $TARGET/.venv/bin/pip install -r $TARGET/requirements.txt"
else
    if [[ ! -x "$TARGET/.venv/bin/pip" ]]; then
        command_exists python3 || die "python3 disappeared; cannot create a virtual environment."
        info "Creating $TARGET/.venv"
        python3 -m venv "$TARGET/.venv" || die "Could not create the virtual environment."
    fi
    info "Installing requirements.txt (this can take a minute)"
    "$TARGET/.venv/bin/pip" install --upgrade pip >/dev/null 2>&1 || true
    "$TARGET/.venv/bin/pip" install -r "$TARGET/requirements.txt" \
        || die "Dependency installation failed. Your checkout is at $TARGET;
fix the error above and re-run scripts/install.sh, or run:
  $TARGET/.venv/bin/pip install -r $TARGET/requirements.txt"
    ok "Python dependencies installed"
fi

# ---------------------------------------------------------------------------
# Seed the starter notification-routing rule so Automation -> Notification
# routing is never blank on a fresh install. Never fatal, and skipped in a
# dry run because nothing is written there.
# ---------------------------------------------------------------------------
step "Notification routing"
if [[ "$DRY_RUN" -eq 1 ]]; then
    info "would seed the default notification routing rule"
else
    seed_status="$(python3 "$TARGET/scripts/seed-notification-rule.py" 2>/dev/null || printf 'unavailable')"
    case "$seed_status" in
        seeded)  ok "default rule added to Automation → Notification routing" ;;
        exists)  info "a routing rule already exists; nothing to do" ;;
        *)       warn "could not seed the default routing rule; skipped." ;;
    esac
fi

# ---------------------------------------------------------------------------
# 6. Desktop launcher.
# ---------------------------------------------------------------------------
if [[ "$SKIP_LAUNCHER" -eq 1 ]]; then
    step "Desktop launcher"
    info "Skipped (--no-launcher). Install it later with:"
    info "  $TARGET/scripts/install-user-desktop.sh"
elif [[ "$DRY_RUN" -eq 1 ]]; then
    # The checkout does not exist yet in a dry run, so the helper cannot be
    # probed — report the command that a real run would execute.
    step "Desktop launcher"
    info "would run: $TARGET/scripts/install-user-desktop.sh --source-dir $TARGET"
elif [[ -x "$TARGET/scripts/install-user-desktop.sh" ]]; then
    step "Installing desktop launcher"
    if "$TARGET/scripts/install-user-desktop.sh" --source-dir "$TARGET"; then
        ok "app-menu launcher installed (no root required)"
    else
        warn "Launcher installation failed; WhatsDuo still runs with:"
        info "  $TARGET/.venv/bin/python -m whatsduo"
    fi
else
    step "Desktop launcher"
    warn "scripts/install-user-desktop.sh not found; skipping."
fi

# ---------------------------------------------------------------------------
# Done.
# ---------------------------------------------------------------------------
step "Done"
info "Install location : $TARGET"
info "Launch           : $TARGET/.venv/bin/python -m whatsduo"
info "App menu         : open “WhatsDuo” (log out and back in if the icon"
info "                   does not appear straight away)"
info "Update later     : $TARGET/scripts/update.sh"
info "Uninstall        : $TARGET/scripts/uninstall.sh   (keeps your data)"
info ""
info "Your accounts, QR logins, configuration and downloads live under"
info "  ${XDG_DATA_HOME:-$HOME/.local/share}/WhatsDuo  and  ${XDG_CONFIG_HOME:-$HOME/.config}"
info "and are not touched by installing or uninstalling."
