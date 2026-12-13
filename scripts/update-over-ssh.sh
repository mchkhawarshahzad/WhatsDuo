#!/usr/bin/env bash
# Non-destructively update a remote WhatsDuo source checkout over SSH.
#
# The remote checkout must be clean. This script fetches the requested ref
# from the SSH Git URL and fast-forwards the *current* remote branch with
# `git merge --ff-only FETCH_HEAD`; it never resets, cleans or checks out a
# different branch. It does not change the remote's `origin` URL.
#
# NOT the local update command: to update a checkout on THIS machine use
# scripts/update.sh. This script reaches ANOTHER computer over SSH, and it
# also has nothing to do with cloning over SSH (`git clone git@github.com:…`).
set -euo pipefail

DEFAULT_GIT_URL="git@github.com:mchkhawarshahzad/WhatsDuo.git"
GIT_URL="$DEFAULT_GIT_URL"
REF="main"
SKIP_DEPS=0
REBUILD_DEB=0
DRY_RUN=0
POSITIONAL=()

usage() {
    cat <<EOF
Usage: scripts/update-over-ssh.sh [options] USER@HOST REMOTE_DIR

Update a clean remote source checkout over SSH to a Git ref.

Arguments:
  USER@HOST     SSH destination (configure ports/keys in ~/.ssh/config)
  REMOTE_DIR    Absolute path to the WhatsDuo checkout on the remote host

Options:
  -r, --ref REF          Branch or tag to fetch and fast-forward to (default: main)
  -u, --git-url URL      Git URL to fetch from (default: $DEFAULT_GIT_URL)
      --skip-deps        Do not run .venv/bin/pip install -r requirements.txt
      --rebuild-deb      Run scripts/build-deb.sh after a successful update
  -n, --dry-run          Print the remote script without connecting
  -h, --help             Show this help

Examples:
  scripts/update-over-ssh.sh deploy@example.org /opt/WhatsDuo
  scripts/update-over-ssh.sh --ref v1.17.0 --skip-deps deploy@example.org /srv/whatsduo
  scripts/update-over-ssh.sh --dry-run deploy@example.org /srv/whatsduo

The remote checkout must have no uncommitted or untracked changes. SSH key
authentication is assumed; use ~/.ssh/config for non-default ports or users.
EOF
}

while [[ $# -gt 0 ]]; do
    case "$1" in
        -r|--ref)
            [[ $# -ge 2 ]] || { echo "Missing value for $1" >&2; exit 2; }
            REF="$2"
            shift 2
            ;;
        -u|--git-url)
            [[ $# -ge 2 ]] || { echo "Missing value for $1" >&2; exit 2; }
            GIT_URL="$2"
            shift 2
            ;;
        --skip-deps)
            SKIP_DEPS=1
            shift
            ;;
        --rebuild-deb)
            REBUILD_DEB=1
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
            POSITIONAL+=("$@")
            break
            ;;
        -*)
            echo "Unknown option: $1" >&2
            usage >&2
            exit 2
            ;;
        *)
            POSITIONAL+=("$1")
            shift
            ;;
    esac
done

if [[ ${#POSITIONAL[@]} -ne 2 ]]; then
    echo "Expected USER@HOST and REMOTE_DIR" >&2
    usage >&2
    exit 2
fi
HOST="${POSITIONAL[0]}"
REMOTE_DIR="${POSITIONAL[1]}"
if [[ "$REMOTE_DIR" != /* ]]; then
    echo "REMOTE_DIR must be an absolute path: $REMOTE_DIR" >&2
    exit 2
fi

read -r -d '' REMOTE_BODY <<'REMOTE' || true
set -euo pipefail

if [[ ! -d "$REMOTE_DIR" ]] || ! git -C "$REMOTE_DIR" rev-parse --is-inside-work-tree >/dev/null 2>&1; then
    echo "Not a Git checkout: $REMOTE_DIR" >&2
    exit 1
fi
if [[ -n "$(git -C "$REMOTE_DIR" status --porcelain)" ]]; then
    echo "Refusing to update: remote checkout has uncommitted or untracked changes" >&2
    exit 1
fi

git -C "$REMOTE_DIR" fetch "$GIT_URL" "$REF"
git -C "$REMOTE_DIR" merge --ff-only FETCH_HEAD

if [[ "$SKIP_DEPS" -eq 0 ]] && [[ -x "$REMOTE_DIR/.venv/bin/pip" ]] && [[ -f "$REMOTE_DIR/requirements.txt" ]]; then
    "$REMOTE_DIR/.venv/bin/pip" install -r "$REMOTE_DIR/requirements.txt"
fi

if [[ "$REBUILD_DEB" -eq 1 ]]; then
    if [[ ! -f "$REMOTE_DIR/scripts/build-deb.sh" ]]; then
        echo "Cannot rebuild DEB: scripts/build-deb.sh is missing" >&2
        exit 1
    fi
    (cd "$REMOTE_DIR" && bash ./scripts/build-deb.sh)
fi

branch="$(git -C "$REMOTE_DIR" symbolic-ref --short HEAD 2>/dev/null || echo detached)"
printf 'Updated %s (%s) to %s\n' "$REMOTE_DIR" "$branch" "$(git -C "$REMOTE_DIR" rev-parse --short HEAD)"
REMOTE

REMOTE_SCRIPT="$(printf 'REMOTE_DIR=%q\nGIT_URL=%q\nREF=%q\nSKIP_DEPS=%d\nREBUILD_DEB=%d\n%s\n' \
    "$REMOTE_DIR" "$GIT_URL" "$REF" "$SKIP_DEPS" "$REBUILD_DEB" "$REMOTE_BODY")"

if [[ "$DRY_RUN" -eq 1 ]]; then
    printf 'Would run:\n  ssh -T %q bash -s\n\n' "$HOST"
    printf '%s\n' "$REMOTE_SCRIPT"
    exit 0
fi

ssh -T "$HOST" bash -s <<< "$REMOTE_SCRIPT"
