#!/usr/bin/env bash
# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later


set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" &>/dev/null && pwd)"
PROJECT_ROOT="$(dirname "$SCRIPT_DIR")"

cd "$PROJECT_ROOT"

source .venv/bin/activate || exit 1

# Colors for terminal background (ANSI OSC 11)
RED="\033]11;#FF0000\007"
GREEN="\033]11;#00FF00\007"

# pytest-watcher calls this script again for every run of the tests
if [ -n "${CALLED_BY_WATCHER:-}" ]; then
  pytest "$@" && printf "$GREEN" || printf "$RED"
else
  CALLED_BY_WATCHER=yes ptw "$PROJECT_ROOT" --now --patterns "**/*.py" --runner "$SCRIPT_DIR/watch-tests.sh" "$@"
fi
