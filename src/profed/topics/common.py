# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import logging
from typing import Dict, List, Optional, Type

from pydantic import BaseModel, ConfigDict, Field, ValidationError


logger = logging.getLogger(__name__)

_SYSTEM_VERBS = {"Tick"}


def validate_payload(model: Type[BaseModel],
                     payload: Dict,
                     topic_name: str,
                     exclude_none: bool = False) -> Optional[Dict]:
    try:
        return model.model_validate(payload).model_dump(exclude_none=exclude_none)
    except ValidationError as exc:
        logger.warning(f"Ignoring malformed {topic_name} event: {payload!r}; {exc}")
        return None


def validate_verb(event_type: str, known_verbs: set, topic_name: str) -> bool:
    if event_type in known_verbs:
        return True

    if event_type not in _SYSTEM_VERBS:
        logger.warning(f"Ignoring malformed {topic_name} event: unknown event type {event_type!r}")
    return False


class ActivityEvent(BaseModel):
    model_config = ConfigDict(extra="allow")

    username: str
    activity: Dict


class StatusEventBase(BaseModel):
    model_config = ConfigDict(extra="allow")
    status_id: str = Field(min_length=1)
    actor_url: Optional[str] = None
    status: Optional[Dict] = None


class StatusEvent(StatusEventBase):
    username: str = Field(min_length=1)


class TimelineEvent(StatusEventBase):
    username: str


class ResolutionEvent(BaseModel):
    model_config = ConfigDict(extra="allow")
    object_id: str = Field(min_length=1)
    version: Optional[str] = None
    cache_end: Optional[str] = None
    attempt: int = 0
    not_found_count: int = 0


class AccountResolutionEvent(BaseModel):
    model_config = ConfigDict(extra="allow")
    source: str = Field(min_length=1)
    sequence_id: int
    ordinal: Optional[int] = None
    attempt: int = 0
    kind: Optional[str] = None
    name: Optional[str] = None
    document: Optional[Dict] = None


class MeLinkEvent(BaseModel):
    model_config = ConfigDict(extra="allow")
    profile_url: str = Field(min_length=1)
    checked_at: str = Field(min_length=1)
    stable_since: str = Field(min_length=1)
    last_modified: Optional[str] = None
    etag: Optional[str] = None
    content_hash: Optional[str] = None


class LinkPreviewEvent(BaseModel):
    model_config = ConfigDict(extra="allow")
    cycle: int = Field(ge=0, default=0)
    checked_at: str = Field(min_length=1)
    stable_since: str = Field(min_length=1)
    failures: int = 0
    card: Optional[Dict] = None
    last_modified: Optional[str] = None
    etag: Optional[str] = None
    content_hash: Optional[str] = None


class LinkPreviewClaimEvent(BaseModel):
    model_config = ConfigDict(extra="allow")
    cycle: int = Field(ge=0)
    attempt: int = Field(ge=0)


class MeLinkClaimEvent(BaseModel):
    model_config = ConfigDict(extra="allow")
    cycle: int = Field(ge=0)
    attempt: int = Field(ge=0)


class ServerObservationEvent(BaseModel):
    model_config = ConfigDict(extra="allow")
    activity_type: str = Field(min_length=1)
    observed_at: str = Field(min_length=1)


class ServerUpdateEvent(BaseModel):
    model_config = ConfigDict(extra="allow")
    checked_at: str = Field(min_length=1)
    stable_since: str = Field(min_length=1)
    failures: int = 0
    software: Optional[str] = None
    features: List[str] = Field(default_factory=list)
    last_modified: Optional[str] = None
    etag: Optional[str] = None
    content_hash: Optional[str] = None

