# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import asyncio
import uuid
from datetime import datetime, timezone
from typing import Annotated, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from profed.core.media_storage import media_storage
from profed.identity import acct_from_username, actor_url_from_username, heuristic_acct
from profed.models.activity_pub import (AnnounceActivity,
                                        CreateActivity,
                                        DeleteActivity,
                                        Note,
                                        UndoAnnounceActivity,
                                        LikeActivity,
                                        UndoLikeActivity)
from profed.models.mastodon import (Account,
                                    DiscussionContext,
                                    Status,
                                    StatusContext,
                                    media_attachments_from_attachment,
                                    mentions_from_tag,
                                    placeholder_account)
from profed.models.activity_pub.vocabulary import public_collection
from profed.models.organization import credits_members
from profed.components.api.c2s.shared.activities import publish_activity
from profed.components.api.c2s.shared.auth import (acting_url,
                                                   claimed_username,
                                                   current_user,
                                                   current_user_optional,
                                                   recorded_person,
                                                   viewer_of)
from profed.components.api.c2s.shared.actors.service import resolve_actor
from profed.components.api.c2s.shared.pagination import cursor_in, only, paginated
from profed.topics.bookmarks_topic import publish_bookmark
from profed.components.api.c2s.shared.known_accounts.service import cached_multiple
from profed.components.api.c2s.shared.known_accounts import storage as known_accounts_storage
from profed.components.api.c2s.shared.statuses import as_objects, service, tree
from profed.components.api.c2s.shared.conversations import storage as conversations_storage
from profed.components.api.c2s.shared.media import storage as media_attachment_storage
from profed.components.api.c2s.shared.organizations import storage as organizations_storage
from profed.components.api.config import cfg
from profed.components.api.http import not_found_if_none
from profed.components.api.c2s.shared.media.files import owner_of, publish_deleted
from profed.components.api.c2s.shared.media.upload import as_type
from profed.models import MediaKind
from profed.sanitize import sanitize_html
from profed import links, mentions

router = APIRouter()
active = False
_config: dict = {}


async def _preliminary_lookup(acct: str):
    row = await (await known_accounts_storage.storage()).get_by_acct(acct)
    return row["actor_url"] if row else None


_preliminary_resolver = mentions.resolver(_preliminary_lookup)


def init(config: dict) -> None:
    global active, _config
    active = True
    _config = config


async def _mention(actor_url: str) -> dict:
    account = await (await known_accounts_storage.storage()).get_by_actor_url(actor_url)
    acct = account["acct"] if account else heuristic_acct(actor_url)
    return {"type": "Mention", "href": actor_url, "name": "@" + acct}


async def attributed(claims: dict) -> str | list[str]:
    async def acting_for() -> Optional[dict]:
        return await (await organizations_storage.storage()).organization(claims["organization"])

    def credited(organization: Optional[dict]) -> bool:
        return organization is not None and credits_members(organization["profile"])

    async def authors(actor_url: str) -> str | list[str]:
        return ([actor_url, actor_url_from_username(claims["person"])]
                if credited(await acting_for()) else
                actor_url)

    return (await authors(actor_url_from_username(claims["preferred_username"]))
            if claims.get("organization") else
            acting_url(claims))


async def account_of(username: str) -> Account:
    return await resolve_actor(username) or placeholder_account(actor_url_from_username(username))


async def credited_in(note: Note, claims: dict) -> dict:
    return {"attributed_to": [await account_of(claims["person"])]} if isinstance(note.attributedTo, list) else {}


class StatusCreate(BaseModel):
    status: str
    visibility: str = "public"
    sensitive: bool = False
    spoiler_text: str = ""
    language: str | None = None
    in_reply_to_id: str | None = None
    media_ids: list[str] = []


@router.post("/statuses")
async def create_status(body: StatusCreate, claims: Annotated[dict, Depends(current_user)]):
    username = claimed_username(claims)

    if len(body.status) > int(_config.get("status_max_characters", 5000)):
        raise HTTPException(status_code=422, detail="status too long")

    if len(body.media_ids) > cfg["max_media_attachments"]:
        raise HTTPException(status_code=422, detail="too many attachments")

    async def attachments():
        def document(row):
            def thumbnails():
                def at(variant):
                    return {"type": "Image", "url": media_storage().url_for(row["file_id"], variant)}

                return ({"preview": at("preview"), "icon": at("icon")}
                        if MediaKind.of(row["content_type"]) is MediaKind.image else
                        {})
            return {key: value
                    for key, value in {"type": as_type(row["content_type"]),
                                       "mediaType": row["content_type"],
                                       "url": row["url"],
                                       "name": row["description"],
                                       "filename": row["filename"],
                                       "width": row["width"],
                                       "height": row["height"],
                                       **thumbnails()}.items()
                    if value is not None}

        async def resolved():
            owned = {row["file_id"]: row
                     for row in await (await media_attachment_storage.storage())
                     .owned_by(body.media_ids, acct_from_username(username))}
            if len(owned) != len(set(body.media_ids)):
                raise HTTPException(status_code=422, detail="unknown attachment")

            return [document(owned[file_id]) for file_id in body.media_ids]

        return await resolved() if body.media_ids else None

    async def direct_recipients(actor_url, in_reply_to, mentioned):
        return (await (await conversations_storage.storage()).recipients_for(in_reply_to["url"], actor_url)
                if in_reply_to else
                mentioned)

    async def addressing(actor_url, in_reply_to, mentioned):
        async def build_adressing(followers, recipients):
            return ({"to": recipients,
                     "cc": [],
                     "tag": list(await asyncio.gather(*(_mention(recipient) for recipient in recipients)))}
                    if body.visibility == "direct" else
                    {"to": [followers], "cc": []}
                    if body.visibility == "private" else
                    {"to": [followers], "cc": [public_collection()]}
                    if body.visibility == "unlisted" else
                    {"to": [public_collection()], "cc": [followers]})
        return await build_adressing(followers=f"{actor_url}/followers",
                                     recipients=(await direct_recipients(actor_url, in_reply_to, mentioned)
                                                 if body.visibility == "direct" else
                                                 []))

    async def replied_to(in_reply_to):
        return ({"cc": [in_reply_to["actor_url"]], "tag": [await _mention(in_reply_to["actor_url"])]}
                if in_reply_to and body.visibility != "direct" else
                {})

    def merged(addressed, reply):
        return {**addressed,
                **{key: addressed.get(key, []) + [entry
                                                  for entry in value
                                                  if entry not in addressed.get(key, [])]
                   for key, value in reply.items()}}

    async def built_note(actor_url, in_reply_to, mentioned, content) -> Note:
        return Note(id=f"{actor_url}/notes/{uuid.uuid4()}",
                    attributedTo=await attributed(claims),
                    content=content,
                    summary=sanitize_html(body.spoiler_text) or None,
                    sensitive=body.sensitive or bool(body.spoiler_text) or None,
                    inReplyTo=in_reply_to["url"] if in_reply_to else None,
                    published=datetime.now(timezone.utc).isoformat(),
                    attachment=await attachments(),
                    **merged(await addressing(actor_url, in_reply_to, mentioned),
                             await replied_to(in_reply_to)))

    def creation(actor_url: str, created: Note) -> CreateActivity:
        return CreateActivity(id=f"{actor_url}#create/{uuid.uuid4()}",
                              actor=actor_url,
                              to=created.to,
                              object=created.model_dump(by_alias=True, exclude_none=True))

    async def answer(created: Note, linked: str, resolved: list) -> Status:
        return Status(id=created.id,
                      created_at=created.published,
                      visibility=body.visibility,
                      sensitive=body.sensitive,
                      spoiler_text=created.summary or "",
                      language=body.language,
                      uri=created.id,
                      url=created.id,
                      content=mentions.linkify_resolved(linked, resolved),
                      mentions=mentions_from_tag(mentions.tag_cc(resolved)[0]),
                      media_attachments=media_attachments_from_attachment(created.attachment or []),
                      profed=await credited_in(created, claims),
                      account=await account_of(username))

    async def posted(actor_url: str, content: str, linked: str, resolved: list) -> Status:
        async def parent() -> Optional[dict]:
            return (_readable(await (await as_objects.storage()).get(body.in_reply_to_id, actor_url))
                    if body.in_reply_to_id else
                    None)

        async def sent(created: Note) -> Status:
            await publish_activity(claims, creation(actor_url, created))
            return await answer(created, linked, resolved)

        return await sent(await built_note(actor_url,
                                           await parent(),
                                           [url for _, _, _, url in resolved if url is not None],
                                           content))

    async def with_content(content: str) -> Status:
        async def with_links(linked: str) -> Status:
            return await posted(actor_url_from_username(username),
                                content,
                                linked,
                                await mentions.resolve_all(linked, _preliminary_resolver))

        return await with_links(links.linkified(content))

    return await with_content(sanitize_html(body.status))


@router.get("/statuses/{status_id}")
async def get_status(status_id: str, claims: Annotated[dict | None, Depends(current_user_optional)]):
    async def shown(row: dict) -> Status:
        return (await service.make_statuses([row], viewer_of(claims)))[0]

    return await shown(await boosted_row(status_id, viewer_of(claims)))


@router.delete("/statuses/{status_id}")
async def delete_status(status_id: str, claims: Annotated[dict, Depends(current_user)], *, delete_media: bool = False):
    async def own_url(actor_url: str) -> Optional[str]:
        return (await (await as_objects.storage()).url_for_author(status_id, actor_url)
                if status_id.isdigit() else
                None)

    async def its_files(url: str) -> list[str]:
        return (await (await media_attachment_storage.storage()).only_in(await owner_of(claims), url)
                if delete_media else
                [])

    async def deleted(actor_url: str, url: str) -> dict:
        files = await its_files(url)
        await publish_activity(claims,
                               DeleteActivity(id=f"{actor_url}#delete/{status_id}", actor=actor_url, object=url))
        await publish_deleted(files, claims)

        return {}

    return await deleted(acting_url(claims), not_found_if_none(await own_url(acting_url(claims)), "status_not_found"))


@router.get("/statuses/{status_id}/context")
async def status_context(status_id: str,
                         claims: Annotated[dict | None, Depends(current_user_optional)],
                         profed_levels: Annotated[Optional[int], Query(ge=1, le=20)] = None,
                         profed_after: Optional[str] = None):
    if not status_id.isdigit():
        return StatusContext()
    storage = await as_objects.storage()
    viewer = viewer_of(claims)
    row = _readable(await storage.get(status_id, viewer))
    if row is None:
        return StatusContext()

    chain = tree.top_down(await storage.discussion_ancestors(row["url"], viewer=viewer))

    async def thread_from(run):
        return ([part for part in await storage.thread_of(run[0]["url"], viewer=viewer) if part["visible"]]
                if run[0].get("visible") else
                run)

    def after():
        try:
            return tree.position(profed_after or "")
        except (ValueError, TypeError):
            raise HTTPException(status_code=422, detail="profed_after is not a cursor of this API")

    async def centered(levels, start):
        runs = tree.runs(chain)
        threads = [await thread_from(run) for run in runs[:-1]] if profed_after is None else []
        top = runs[-1][0]["url"]
        structure = tree.centered(threads,
                                  top,
                                  await storage.discussion_of(top, viewer=viewer),
                                  levels,
                                  await storage.reply_counts([part["url"] for thread in threads for part in thread])
                                  if threads else
                                  {})
        shown, following = tree.page(structure["replies"], start)
        below = [*(part for part in structure["focus"]["parts"] if part["url"] != row["url"]),
                 *(part for unit in shown for part in unit["parts"])]
        return DiscussionContext(ancestors=await service.make_statuses([part
                                                                        for unit in structure["ancestors"]
                                                                        for part in unit["parts"]],
                                                                       viewer),
                                 descendants=await service.make_statuses(below, viewer),
                                 profed=tree.envelope({**structure, "replies": shown}, following))

    async def as_mastodon():
        below = tree.depth_first(await storage.discussion_of(row["url"], viewer=viewer), row["url"])
        above = [part for part in chain if part["url"] != row["url"]]
        return StatusContext(ancestors=await service.make_statuses(above, viewer),
                             descendants=await service.make_statuses(below, viewer))

    return await (as_mastodon() if profed_levels is None else centered(profed_levels, after()))


@router.post("/statuses/{status_id}/favourite")
async def favourite_status(status_id: str, claims: Annotated[dict, Depends(current_user)]):
    async def liked(row: dict, actor_url: str) -> Status:
        if await (await as_objects.storage()).own_reaction(actor_url, row["content"]["url"]) is None:
            await publish_activity(claims,
                                   LikeActivity(id=f"{actor_url}#like/{uuid.uuid4()}",
                                                actor=actor_url,
                                                object=row["content"]["url"],
                                                published=datetime.now(timezone.utc).isoformat(),
                                                to=[row["content"]["actor"]]))
        return reaction_state((await service.make_statuses([row], actor_url))[0], favourited=True)

    return await liked(await boosted_row(status_id, viewer_of(claims)), acting_url(claims))


@router.post("/statuses/{status_id}/unfavourite")
async def unfavourite_status(status_id: str, claims: Annotated[dict, Depends(current_user)]):
    async def unliked(row: dict, actor_url: str) -> Status:
        async def undone(own: Optional[dict]) -> None:
            if own is not None:
                await publish_activity(claims,
                                       UndoLikeActivity(id=f"{actor_url}#undo/{uuid.uuid4()}",
                                                        actor=actor_url,
                                                        to=[row["content"]["actor"]],
                                                        object=LikeActivity(id=own["reaction_url"],
                                                                            actor=actor_url,
                                                                            object=row["content"]["url"])))

        await undone(await (await as_objects.storage()).own_reaction(actor_url, row["content"]["url"]))
        return reaction_state((await service.make_statuses([row], actor_url))[0], favourited=False)

    return await unliked(await boosted_row(status_id, viewer_of(claims)), acting_url(claims))


def _readable(row: dict | None) -> dict | None:
    if row is not None and not row["visible"]:
        raise HTTPException(status_code=403, detail="status_not_visible")
    return row


async def boosted_row(status_id: str, viewer: Optional[str]) -> dict:
    async def stored() -> Optional[dict]:
        return _readable(await (await as_objects.storage()).get(status_id, viewer)
                         if status_id.isdigit() else
                         None)

    def with_content(row: Optional[dict]) -> Optional[dict]:
        return row if row is not None and row["content"] is not None else None

    return not_found_if_none(with_content(await stored()), "status_not_found")


async def bookmark_state(status_id: str, claims: dict, *, bookmarked: bool) -> Status:
    def marked(status: Status) -> Status:
        return status.model_copy(update={"bookmarked": bookmarked,
                                         **({"reblog": status.reblog.model_copy(update={"bookmarked": bookmarked})}
                                            if status.reblog is not None else
                                            {})})

    async def kept(row: dict, actor_url: str) -> Status:
        await publish_bookmark("added" if bookmarked else "removed",
                               actor_url,
                               row["content"]["url"],
                               **recorded_person(claims))
        return marked((await service.make_statuses([row], actor_url))[0])

    return await kept(await boosted_row(status_id, viewer_of(claims)), acting_url(claims))


def tallied(status: Status, flag: str, count: str, *, on: bool) -> Status:
    def counted(content: Status) -> Status:
        return (content
                if getattr(content, flag) == on else
                content.model_copy(update={flag: on, count: max(getattr(content, count) + (1 if on else -1), 0)}))

    def shown(content: Status) -> Status:
        return (status.model_copy(update={"reblog": content, flag: on, count: getattr(content, count)})
                if status.reblog is not None else
                content)

    return shown(counted(status.reblog or status))


def reaction_state(status: Status, *, favourited: bool) -> Status:
    return tallied(status, "favourited", "favourites_count", on=favourited)


def boost_state(status: Status, *, reblogged: bool) -> Status:
    return tallied(status, "reblogged", "reblogs_count", on=reblogged)


@router.post("/statuses/{status_id}/reblog")
async def reblog_status(status_id: str, claims: Annotated[dict, Depends(current_user)]):
    async def boosted(row: dict, actor_url: str) -> Status:
        if await (await as_objects.storage()).boost_of(actor_url, row["content"]["url"]) is None:
            await publish_activity(claims,
                                   AnnounceActivity(id=f"{actor_url}#announce/{uuid.uuid4()}",
                                                    actor=actor_url,
                                                    object=row["content"]["url"],
                                                    published=datetime.now(timezone.utc).isoformat(),
                                                    to=[public_collection()],
                                                    cc=[f"{actor_url}/followers", row["content"]["actor"]]))
        return boost_state((await service.make_statuses([row], actor_url))[0], reblogged=True)

    return await boosted(await boosted_row(status_id, viewer_of(claims)), acting_url(claims))


@router.post("/statuses/{status_id}/unreblog")
async def unreblog_status(status_id: str, claims: Annotated[dict, Depends(current_user)]):
    async def unboosted(row: dict, actor_url: str) -> Status:
        async def undone(announce_url: Optional[str]) -> None:
            if announce_url is not None:
                await publish_activity(claims,
                                       UndoAnnounceActivity(id=f"{actor_url}#undo/{uuid.uuid4()}",
                                                            actor=actor_url,
                                                            object=AnnounceActivity(id=announce_url,
                                                                                    actor=actor_url,
                                                                                    object=row["content"]["url"])))

        await undone(await (await as_objects.storage()).boost_of(actor_url, row["content"]["url"]))
        return boost_state((await service.make_statuses([row], actor_url))[0], reblogged=False)

    return await unboosted(await boosted_row(status_id, viewer_of(claims)), acting_url(claims))


async def _listed_by(status_id: str, viewer: Optional[str], limit: int, max_id, since_id, actors_of) -> list:
    row = await boosted_row(status_id, viewer)
    rows = await actors_of(await as_objects.storage(), row["content"]["url"], limit, max_id, since_id)
    accounts = await cached_multiple([row["actor_url"] for row in rows])
    return [{"mastodon_id": row["mastodon_id"], "account": accounts[row["actor_url"]]}
            for row in rows
            if row["actor_url"] in accounts]


@router.get("/statuses/{status_id}/favourited_by")
@paginated(convert=only("account"), cursor=cursor_in("mastodon_id"))
async def favourited_by(status_id: str,
                        claims: Annotated[dict, Depends(current_user)],
                        limit: int = Query(default=40, ge=1, le=80),
                        max_id: Optional[str] = Query(default=None),
                        since_id: Optional[str] = Query(default=None)):
    return await _listed_by(status_id,
                            viewer_of(claims),
                            limit,
                            max_id,
                            since_id,
                            lambda store, url, n, older, newer: store.reacted_by(url, n, older, newer))


@router.get("/statuses/{status_id}/reblogged_by")
@paginated(convert=only("account"), cursor=cursor_in("mastodon_id"))
async def reblogged_by(status_id: str,
                       claims: Annotated[dict, Depends(current_user)],
                       limit: int = Query(default=40, ge=1, le=80),
                       max_id: Optional[str] = Query(default=None),
                       since_id: Optional[str] = Query(default=None)):
    return await _listed_by(status_id,
                            viewer_of(claims),
                            limit,
                            max_id,
                            since_id,
                            lambda store, url, n, older, newer: store.boosted_by(url, n, older, newer))


@router.post("/statuses/{status_id}/bookmark")
async def bookmark_status(status_id: str, claims: Annotated[dict, Depends(current_user)]):
    return await bookmark_state(status_id, claims, bookmarked=True)


@router.post("/statuses/{status_id}/unbookmark")
async def unbookmark_status(status_id: str, claims: Annotated[dict, Depends(current_user)]):
    return await bookmark_state(status_id, claims, bookmarked=False)


@router.post("/statuses/{status_id}/pin")
async def pin_status(status_id: str, claims: Annotated[dict, Depends(current_user)]):
    raise HTTPException(status_code=404, detail="status_not_found")


@router.post("/statuses/{status_id}/unpin")
async def unpin_status(status_id: str, claims: Annotated[dict, Depends(current_user)]):
    raise HTTPException(status_code=404, detail="status_not_found")


@router.put("/statuses/{status_id}")
async def edit_status(status_id: str, claims: Annotated[dict, Depends(current_user)]):
    raise HTTPException(status_code=404, detail="status_not_found")


@router.get("/statuses/{status_id}/history")
async def status_history(status_id: str, claims: Annotated[dict | None, Depends(current_user_optional)]):
    raise HTTPException(status_code=404, detail="status_not_found")


@router.get("/statuses/{status_id}/source")
async def status_source(status_id: str, claims: Annotated[dict, Depends(current_user)]):
    raise HTTPException(status_code=404, detail="status_not_found")


@router.get("/scheduled_statuses")
async def get_scheduled_statuses(claims: Annotated[dict, Depends(current_user)]):
    return []

