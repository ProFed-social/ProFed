# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import hashlib
from collections.abc import Callable, Mapping
from functools import partial
from fastapi import HTTPException
from fastapi.responses import JSONResponse, Response
from profed.sanitize import sanitize_egress, sanitize_as_object, sanitize_c2s_object, skip_nothing


def _hash_of_body(response) -> str:
    return f'"{hashlib.sha256(response.body).hexdigest()}"'


class ActivityPubJSONResponse(JSONResponse):
    media_type = "application/activity+json"
    added: Mapping[str, str | Callable[[Response], str]] = {"Cache-Control": "max-age=180, public"}

    def __init__(self,
                 *args,
                 status_code: int = 200,
                 headers: Mapping[str, str | Callable[[Response], str]] | None = None,
                 **kwargs):
        super().__init__(*args, status_code=status_code, **kwargs)
        self.headers.update({k: v if isinstance(v, str) else v(self)
                             for k, v in {**self.added, **(headers or {})}.items()})

    def render(self, content):
        return super().render(sanitize_egress(content, sanitize_as_object, "activitypub response"))


class PublicActivityPubResponse(ActivityPubJSONResponse):
    added = {**ActivityPubJSONResponse.added, "ETag": _hash_of_body, "Vary": "Signature"}


class PrivateActivityPubResponse(PublicActivityPubResponse):
    added = {**PublicActivityPubResponse.added, "Cache-Control": "max-age=180, private"}


class MastodonJSONResponse(JSONResponse):
    def __init__(self, *args, status_code: int = 200, skip=skip_nothing, **kwargs):
        self._skip = skip
        super().__init__(*args, status_code=status_code, **kwargs)

    def render(self, content):
        sanitise = partial(sanitize_c2s_object, skip=self._skip)
        return super().render(sanitize_egress(content, sanitise, "mastodon response"))


def not_found_if_none(value, detail: str | None = None):
    if value is None:
        raise HTTPException(status_code=404, detail=detail)
    return value

