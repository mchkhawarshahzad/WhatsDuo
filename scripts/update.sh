#!/usr/bin/env bash
# Update an existing WhatsDuo source checkout on this machine.
#
# Non-destructive by design: it refuses to run on a checkout with uncommitted
# or untracked changes, then fetches and fast-forwards the *current* branch
# with `git merge --ff-only`. It never resets, cleans, force-pulls, stashes or
# switches branches, and it never changes the configured `origin` — HTTPS and
# SSH remotes both work exactly as you configured them.
#
# Account profiles, QR logins, cookies, configuration and downloads live
# outside the checkout and are never touched.
#
# For updating a checkout on ANOTHER machine over SSH, use
# scripts/update-over-ssh.sh instead — that is a different tool.
set -euo pipefail

DEFAULT_URL="https://github.com/mchkhawarshahzad/WhatsDuo.git"

DIR=""
REF=""
GIT_URL=""      # empty = fetch from the configured `origin`, whatever its URL is
SKIP_DEPS=0
LAUNCH=0
DRY_RUN=0

usage() {
    cat <<EOF
Usage: scripts/update.sh [options]

Update an existing WhatsDuo checkout on this machine.

Options:
  -d, --dir DIR      Checkout to update (default: the checkout containing
                     this script)
  -r, --ref REF      Branch or tag to fast-forward to (default: the current
                     branch; required when HEAD is detached)
  -u, --git-url URL  Fetch from this URL instead of the configured origin.
                     The configured origin is never modified.
      --skip-deps    Do not refresh .venv from requirements.txt
      --launch       Start WhatsDuo afterwards, but only if it is not
                     already running
  -n, --dry-run      Show exactly what would happen, then stop
  -h, --help         Show this help

Safety:
  * Refuses to run if the checkout has uncommitted or untracked changes.
  * Fetches and fast-forwards only (git merge --ff-only).
  * Never resets, cleans, force-pulls, stashes or switches branches.
  * Never deletes accounts, QR logins, cookies, configuration or downloads.
  * Never changes your configured origin remote.

This updates THIS machine's checkout. To update a checkout on another host,
use scripts/update-over-ssh.sh.

Examples:
  scripts/update.sh
  scripts/update.sh --ref main
  scripts/update.sh --dir "\$HOME/WhatsDuo" --skip-deps
  scripts/update.sh --dry-run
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
            DIR="$2"
            shift 2
            ;;
        -r|--ref)
            [[ $# -ge 2 ]] || usage_error "Missing value for $1"
            REF="$2"
            shift 2
            ;;
        -u|--git-url)
            [[ $# -ge 2 ]] || usage_error "Missing value for $1"
            GIT_URL="$2"
            shift 2
            ;;
        --skip-deps) SKIP_DEPS=1; shift ;;
        --launch) LAUNCH=1; shift ;;
        -n|--dry-run) DRY_RUN=1; shift ;;
        -h|--help) usage; exit 0 ;;
        -*) usage_error "Unknown option: $1" ;;
        *) usage_error "Unexpected argument: $1" ;;
    esac
done

# Default to the checkout this script lives in.
if [[ -z "$DIR" ]]; then
    DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
fi

# ---------------------------------------------------------------------------
# Validate the checkout.
# ---------------------------------------------------------------------------
[[ -d "$DIR" ]] || die "Not a directory: $DIR"

if ! git -C "$DIR" rev-parse --is-inside-work-tree >/dev/null 2>&1; then
    die "Not a Git checkout: $DIR
If this is a fresh install, run scripts/install.sh instead."
fi

if [[ ! -f "$DIR/whatsduo/__init__.py" ]]; then
    die "$DIR is a Git repository but not a WhatsDuo checkout
(whatsduo/__init__.py is missing). Nothing was changed."
fi

DIR="$(cd "$DIR" && pwd)"

# This is an unattended update of a public repository: git must never block on
# a username/password or SSH passphrase prompt. Only *interactive* prompting
# is disabled — credentials already stored in a credential helper are still
# used normally — so a genuine authentication problem surfaces immediately as
# a clear error instead of hanging the update waiting for input.
export GIT_TERMINAL_PROMPT=0
export GIT_ASKPASS="/bin/false"
export GCM_INTERACTIVE=never
if [[ -z "${GIT_SSH_COMMAND:-}" ]] \
    && ! git -C "$DIR" config --get core.sshCommand >/dev/null 2>&1; then
    # Respect a custom core.sshCommand; otherwise never ask for a key
    # passphrase either.
    export GIT_SSH_COMMAND="ssh -oBatchMode=yes"
fi

step "Checking $DIR"

DIRTY="$(git -C "$DIR" status --porcelain 2>/dev/null || true)"
if [[ -n "$DIRTY" ]]; then
    printf '\nError: refusing to update — this checkout has local changes:\n\n' >&2
    printf '%s\n\n' "$DIRTY" >&2
    printf 'Nothing was changed. Commit, stash or move these files first,\n' >&2
    printf 'then run scripts/update.sh again.\n' >&2
    exit 1
fi
ok "checkout is clean"

# ---------------------------------------------------------------------------
# Determine the ref to fast-forward to.
# ---------------------------------------------------------------------------
if [[ -z "$REF" ]]; then
    if ! REF="$(git -C "$DIR" symbolic-ref --short -q HEAD)"; then
        die "HEAD is detached, so there is no branch to update.
Pass one explicitly:  scripts/update.sh --ref main"
    fi
fi
info "Target ref: $REF"

# ---------------------------------------------------------------------------
# Determine where to fetch from — without ever changing `origin`.
# ---------------------------------------------------------------------------
if [[ -n "$GIT_URL" ]]; then
    FETCH_SRC="$GIT_URL"
elif git -C "$DIR" remote get-url origin >/dev/null 2>&1; then
    FETCH_SRC="origin"
else
    FETCH_SRC="$DEFAULT_URL"
fi
info "Fetching from: $FETCH_SRC"

OLD_HEAD="$(git -C "$DIR" rev-parse HEAD)"
OLD_DESC="$(git -C "$DIR" describe --tags --always 2>/dev/null || printf '%s' "$OLD_HEAD")"
OLD_APP="$(sed -n 's/^__version__[[:space:]]*=[[:space:]]*"\([^"]*\)".*/\1/p' \
    "$DIR/whatsduo/__init__.py" 2>/dev/null | head -n1)"
[[ -n "$OLD_APP" ]] || OLD_APP="(unknown)"

if [[ "$DRY_RUN" -eq 1 ]]; then
    step "Dry run — nothing was changed"
    info "would run: git -C \"$DIR\" fetch $FETCH_SRC $REF"
    info "would run: git -C \"$DIR\" merge --ff-only FETCH_HEAD"
    if [[ "$SKIP_DEPS" -eq 0 ]]; then
        info "would refresh $DIR/.venv from requirements.txt"
    fi
    info "version now: $OLD_APP ($OLD_DESC)"
    exit 0
fi

# ---------------------------------------------------------------------------
# Fetch and fast-forward.
# ---------------------------------------------------------------------------
step "Fetching"
if ! git -C "$DIR" fetch "$FETCH_SRC" "$REF"; then
    die "Fetch failed. Nothing was changed.

This repository is public, so no username or password is ever needed and
this script never prompts for one. Check your network, and that '$REF'
exists on '$FETCH_SRC'.

If git reported a credential or permission problem, your origin probably
does not point at the public repository. Inspect it with:
  git -C \"$DIR\" remote -v

To authenticate once against a private mirror, run the fetch yourself so the
credentials get stored, then re-run this script:
  git -C \"$DIR\" fetch $FETCH_SRC $REF"
fi

step "Applying update (fast-forward only)"
if ! git -C "$DIR" merge --ff-only FETCH_HEAD; then
    die "Could not fast-forward $REF.
Your local branch has diverged from $FETCH_SRC, and this script will never
force the issue. Nothing was changed. Inspect the situation with:
  git -C \"$DIR\" log --oneline --graph --decorate -10
and reconcile it manually."
fi

NEW_HEAD="$(git -C "$DIR" rev-parse HEAD)"
NEW_DESC="$(git -C "$DIR" describe --tags --always 2>/dev/null || printf '%s' "$NEW_HEAD")"
NEW_APP="$(sed -n 's/^__version__[[:space:]]*=[[:space:]]*"\([^"]*\)".*/\1/p' \
    "$DIR/whatsduo/__init__.py" 2>/dev/null | head -n1)"
[[ -n "$NEW_APP" ]] || NEW_APP="(unknown)"

step "Version"
info "before: $OLD_APP  ($OLD_DESC)"
info "after : $NEW_APP  ($NEW_DESC)"

if [[ "$OLD_HEAD" == "$NEW_HEAD" ]]; then
    ok "already up to date — no changes were needed"
else
    ok "updated $(git -C "$DIR" rev-parse --short "$OLD_HEAD") -> $(git -C "$DIR" rev-parse --short "$NEW_HEAD")"
fi

# ---------------------------------------------------------------------------
# Refresh Python dependencies.
# ---------------------------------------------------------------------------
if [[ "$SKIP_DEPS" -eq 1 ]]; then
    step "Python dependencies"
    info "Skipped (--skip-deps)"
else
    step "Refreshing Python dependencies"
    if [[ ! -x "$DIR/.venv/bin/pip" ]]; then
        info "No virtual environment yet; creating $DIR/.venv"
        if ! python3 -m venv "$DIR/.venv"; then
            warn "Could not create the virtual environment; dependencies were not refreshed."
            warn "Install python3-venv (Debian/Ubuntu) and re-run."
        fi
    fi
    if [[ -x "$DIR/.venv/bin/pip" && -f "$DIR/requirements.txt" ]]; then
        if "$DIR/.venv/bin/pip" install -r "$DIR/requirements.txt"; then
            ok "dependencies are up to date"
        else
            warn "Dependency refresh failed. The code is updated, but the"
            warn "environment may be stale. Re-run with:"
            info "  $DIR/.venv/bin/pip install -r $DIR/requirements.txt"
        fi
    else
        warn "requirements.txt or .venv/bin/pip missing; skipped."
    fi
fi

# ---------------------------------------------------------------------------
# Seed the starter notification-routing rule. Never fatal: a cosmetic starter
# rule must not be able to fail an update. The helper always exits 0 and
# prints one status word, so `set -e` is safe here.
# ---------------------------------------------------------------------------
step "Notification routing"
seed_status="$(python3 "$DIR/scripts/seed-notification-rule.py" 2>/dev/null || printf 'unavailable')"
case "$seed_status" in
    seeded)  ok "default rule added to Automation → Notification routing" ;;
    exists)  info "a routing rule already exists; nothing to do" ;;
    *)       warn "could not seed the default routing rule; skipped." ;;
esac

# ---------------------------------------------------------------------------
# Optional launch — never a second instance.
# ---------------------------------------------------------------------------
instance_running() {
    # Prefer D-Bus name ownership: precise, and cannot match this script.
    if command -v dbus-send >/dev/null 2>&1; then
        if dbus-send --session --dest=org.freedesktop.DBus --type=method_call \
            --print-reply /org/freedesktop/DBus \
            org.freedesktop.DBus.NameHasOwner \
            "string:org.whatsduo.WhatsDuo" 2>/dev/null | grep -q 'boolean true'; then
            return 0
        fi
    fi
    # Fallback: match only the app's own interpreter invocation, so this
    # script's own command line can never match it.
    command -v pgrep >/dev/null 2>&1 || return 1
    pgrep -f '(python[0-9.]*) (-m whatsduo|.*whatsduo\.py)' >/dev/null 2>&1
}

if [[ "$LAUNCH" -eq 1 ]]; then
    step "Launching"
    if instance_running; then
        info "WhatsDuo is already running — not starting a second copy."
    elif [[ -x "$DIR/.venv/bin/python" ]]; then
        info "Starting WhatsDuo…"
        (cd "$DIR" && nohup ./.venv/bin/python -m whatsduo >/dev/null 2>&1 &)
        ok "launched"
    else
        warn "$DIR/.venv/bin/python not found; cannot launch."
    fi
fi

step "Update complete"
info "Checkout: $DIR"
info "Launch   : $DIR/.venv/bin/python -m whatsduo"
info "If WhatsDuo is already running, restart it to pick up the new code."
