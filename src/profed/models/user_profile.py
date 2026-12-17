# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from pydantic import BaseModel, ConfigDict, Field
from .resume import Resume


class MediaReference(BaseModel):
    model_config = ConfigDict(extra="forbid")

    media_id: str
    variants: set[str] = set()


class UserProfile(BaseModel):
    model_config = ConfigDict(extra="allow")

    username: str
    name: str | None = None
    summary: str | None = None
    resume: Resume | None = None
    fields: list[dict] = Field(default_factory=list)
    avatar: MediaReference | None = None
    header: MediaReference | None = None
    locked: bool = False
    bot: bool = False
    discoverable: bool | None = None
    public_key_pem: str | None = None
    private_key_pem: str | None = Field(default=None, exclude=True)

