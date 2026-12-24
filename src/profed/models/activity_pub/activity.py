# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from typing import Annotated, Any
from .activity_streams import ActivityStreamsObject
from .fields import ActivityType, ActorRef


class IncomingActivity(BaseModel):
    model_config = ConfigDict(extra="allow", populate_by_name=True)

    id: str
    type: Annotated[ActivityType, Field(min_length=1)]
    actor: ActorRef | None = None


class Activity(ActivityStreamsObject):
    model_config = ConfigDict(extra="allow", populate_by_name=True)

    actor: ActorRef
    object: dict[str, Any] | str
    published: str | None = None
    to: list[str] | None = None
    cc: list[str] | None = None


class CreateActivity(Activity):
    type: str = "Create"


class UpdateActivity(Activity):
    type: str = "Update"


class DeleteActivity(Activity):
    type: str = "Delete"


class AcceptActivity(Activity):
    type: str = "Accept"


class RejectActivity(Activity):
    type: str = "Reject"


class AnnounceActivity(Activity):
    type: str = "Announce"


class UndoAnnounceActivity(ActivityStreamsObject):
    type: str = "Undo"
    actor: ActorRef
    object: AnnounceActivity


class LikeActivity(Activity):
    type: str = "Like"
    content: str | None = None


class UndoLikeActivity(ActivityStreamsObject):
    type: str = "Undo"
    actor: ActorRef
    to: list[str]
    object: LikeActivity


class EmojiReactActivity(Activity):
    type: str = "EmojiReact"
    content: Annotated[str, Field(min_length=1)]


class UndoEmojiReactActivity(ActivityStreamsObject):
    type: str = "Undo"
    actor: ActorRef
    to: list[str]
    object: EmojiReactActivity


class FollowActivity(ActivityStreamsObject):
    type: str = "Follow"
    actor: ActorRef
    object: ActorRef

    @field_validator("actor", "object")
    @classmethod
    def must_be_nonempty(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("must not be empty")
        return v


class UndoFollowActivity(ActivityStreamsObject):
    type: str = "Undo"
    actor: ActorRef
    object: FollowActivity

    @field_validator("actor")
    @classmethod
    def actor_must_be_nonempty(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("must not be empty")
        return v

    @model_validator(mode="after")
    def actor_must_match_follow_actor(self) -> "UndoFollowActivity":
        if self.actor != self.object.actor:
            raise ValueError("Undo actor must match Follow actor")
        return self

