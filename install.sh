#!/usr/bin/env bash
set -euo pipefail

REPO_DIR="$(cd -- "$(dirname -- "$0")" && pwd -P)"
exec python3 -I -B "$REPO_DIR/skills/team/scripts/install.py" "$@"
