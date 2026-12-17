# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import os
from contextlib import contextmanager
from unittest.mock import patch

from profed.core.config import config, raw


@contextmanager
def configured(sections: dict[str, dict]):
    with (patch.object(raw, "paths", []),
          patch.object(raw, "argv", ["", *(f"--{section}.{key}={value}"
                                           for section, values in sections.items()
                                           for key, value in values.items())]),
          patch.object(raw, "_raw", None),
          patch.object(config, "_config", None),
          patch.object(os, "environ", {key: value
                                       for key, value in os.environ.items()
                                       if not key.startswith("PROFED_")})):
        config.reset()
        yield config()

