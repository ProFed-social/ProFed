# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import uuid
from datetime import datetime, timezone
from typing import Annotated, NoReturn, Optional

from fastapi import APIRouter, Depends, HTTPException

from profed.emoji import is_emoji
from profed.models.activity_pub import EmojiReactActivity, LikeActivity, UndoEmojiReactActivity, UndoLikeActivity
from profed.models.mastodon import Status
from profed.components.api.c2s.shared.activities import publish_activity
from profed.components.api.c2s.shared.auth import acting_url, current_user, viewer_of
from profed.components.api.c2s.shared.known_servers.service import understands_reactions
from profed.components.api.c2s.shared.statuses import as_objects, service
from profed.components.api.c2s.v1.statuses.router import boosted_row, reaction_state
from .storage import storage as reaction_formats

router = APIRouter()
active = False


def init(config: dict) -> None:
    global active
    active = True


def checked_emoji(emoji: str) -> str:
    def refused() -> NoReturn:
        raise HTTPException(status_code=400, detail="not_a_single_emoji")

    return emoji if is_emoji(emoji) else refused()


def without_own(reactions: list[dict]) -> list[dict]:
    return [entry
            for entry in ({**entry, "count": entry["count"] - 1, "me": False} if entry["me"] else entry
                          for entry in reactions)
            if entry["count"] > 0]


def shown_reactions(status: Status) -> list[dict]:
    return (status.reblog or status).pleroma.get("emoji_reactions", [])


def with_breakdown(status: Status, reactions: list[dict]) -> Status:
    def broken_down(content: Status) -> Status:
        return content.model_copy(update={"pleroma": {**content.pleroma, "emoji_reactions": reactions}})

    return (status.model_copy(update={"reblog": broken_down(status.reblog)})
            if status.reblog is not None else
            broken_down(status))


async def undo_reaction(claims: dict, actor_url: str, row: dict, own: dict) -> None:
    def undone(verb: Optional[str]) -> UndoEmojiReactActivity | UndoLikeActivity:
        return (UndoEmojiReactActivity(id=f"{actor_url}#undo/{uuid.uuid4()}",
                                       actor=actor_url,
                                       to=[row["content"]["actor"]],
                                       object=EmojiReactActivity(id=own["reaction_url"],
                                                                 actor=actor_url,
                                                                 object=row["content"]["url"],
                                                                 content=own["emoji"]))
                if verb == "EmojiReact" else
                UndoLikeActivity(id=f"{actor_url}#undo/{uuid.uuid4()}",
                                 actor=actor_url,
                                 to=[row["content"]["actor"]],
                                 object=LikeActivity(id=own["reaction_url"],
                                                     actor=actor_url,
                                                     object=row["content"]["url"])))

    await publish_activity(claims, undone(await (await reaction_formats()).verb_of(own["reaction_url"])))


async def own_reaction(row: dict, actor_url: str) -> Optional[dict]:
    return await (await as_objects.storage()).own_reaction(actor_url, row["content"]["url"])


@router.put("/pleroma/statuses/{status_id}/reactions/{emoji}")
async def react(status_id: str, emoji: str, claims: Annotated[dict, Depends(current_user)]) -> Status:
    def with_own(reactions: list[dict], chosen: str) -> list[dict]:
        def counted(kept: list[dict]) -> list[dict]:
            return [*(entry for entry in kept if entry["name"] != chosen),
                    {"name": chosen,
                     "count": next((entry for entry in kept if entry["name"] == chosen), {"count": 0})["count"] + 1,
                     "me": True}]

        return counted(without_own(reactions))

    def reacted(status: Status, chosen: str) -> Status:
        def chosen_already(reactions: list[dict]) -> bool:
            return any(entry["me"] and entry["name"] == chosen for entry in reactions)

        def kept(reactions: list[dict]) -> list[dict]:
            return reactions if chosen_already(reactions) else with_own(reactions, chosen)

        def shown(reactions: list[dict]) -> Status:
            return reaction_state(with_breakdown(status, kept(reactions)), favourited=True)

        return shown(shown_reactions(status))

    def emoji_react(actor_url: str, row: dict, chosen: str) -> EmojiReactActivity:
        return EmojiReactActivity(id=f"{actor_url}#react/{uuid.uuid4()}",
                                  actor=actor_url,
                                  object=row["content"]["url"],
                                  content=chosen,
                                  published=datetime.now(timezone.utc).isoformat(),
                                  to=[row["content"]["actor"]])

    def degraded_like(actor_url: str, row: dict, chosen: str) -> LikeActivity:
        return LikeActivity.model_validate({"id": f"{actor_url}#like/{uuid.uuid4()}",
                                            "actor": actor_url,
                                            "object": row["content"]["url"],
                                            "content": chosen,
                                            "published": datetime.now(timezone.utc).isoformat(),
                                            "to": [row["content"]["actor"]],
                                            "_misskey_reaction": chosen})

    async def published(chosen: str, row: dict, actor_url: str, own: Optional[dict]) -> None:
        if own is not None and own["emoji"] != chosen:
            await undo_reaction(claims, actor_url, row, own)
        if own is None or own["emoji"] != chosen:
            await publish_activity(claims,
                                   emoji_react(actor_url, row, chosen)
                                   if await understands_reactions(row["content"]["actor"]) else
                                   degraded_like(actor_url, row, chosen))

    async def answered(chosen: str, row: dict, actor_url: str) -> Status:
        await published(chosen, row, actor_url, await own_reaction(row, actor_url))
        return reacted((await service.make_statuses([row], actor_url))[0], chosen)

    return await answered(checked_emoji(emoji), await boosted_row(status_id, viewer_of(claims)), acting_url(claims))


@router.delete("/pleroma/statuses/{status_id}/reactions/{emoji}")
async def unreact(status_id: str, emoji: str, claims: Annotated[dict, Depends(current_user)]) -> Status:
    def unreacted(status: Status) -> Status:
        return reaction_state(with_breakdown(status, without_own(shown_reactions(status))), favourited=False)

    async def taken_back(row: dict, actor_url: str) -> Status:
        async def undone(own: Optional[dict]) -> None:
            if own is not None:
                await undo_reaction(claims, actor_url, row, own)

        await undone(await own_reaction(row, actor_url))
        return unreacted((await service.make_statuses([row], actor_url))[0])

    checked_emoji(emoji)
    return await taken_back(await boosted_row(status_id, viewer_of(claims)), acting_url(claims))

