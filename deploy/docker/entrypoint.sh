#!/bin/sh
# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

set -eu

if [ -n "${PROFED_STATIC_TARGET:-}" ] && [ -d "${PROFED_STATIC_TARGET}" ]; then
    python - "${PROFED_STATIC_TARGET}" <<'SYNC'
import filecmp
import pathlib
import shutil
import sys

import profed.components.client as client

source = pathlib.Path(client.__path__[0]) / "static"
target = pathlib.Path(sys.argv[1])
wanted = {path.relative_to(source) for path in source.rglob("*") if path.is_file()}

for relative in sorted(wanted):
    destination = target / relative
    if not destination.exists() or not filecmp.cmp(source / relative, destination, shallow=False):
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source / relative, destination)

for path in sorted((path for path in target.rglob("*") if path.is_file()), reverse=True):
    if path.relative_to(target) not in wanted:
        path.unlink()

for path in sorted((path for path in target.rglob("*") if path.is_dir()), reverse=True):
    if not any(path.iterdir()):
        path.rmdir()
SYNC
fi

exec "$@"

