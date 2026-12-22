# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import io

from starlette.datastructures import Headers, UploadFile


def uploaded(data: bytes, name: str = "picture.jpg", content_type: str = "image/jpeg") -> UploadFile:
    return UploadFile(io.BytesIO(data), size=len(data), filename=name, headers=Headers({"content-type": content_type}))

