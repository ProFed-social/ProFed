# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from datetime import datetime, timezone
from html import escape
from pydantic import BaseModel, Field, field_serializer
from typing import Any

from .media_object import MediaKind
from .activity_pub.attribution import credited
from .activity_pub.shapes import listed
from .activity_pub.vocabulary import public_collection
from .organization_facts import OrganizationFacts, facts_of
from .resume import Resume
from profed.identity import account_id_of, domain, heuristic_acct
from profed.sanitize import sanitize_html, strip_tags


def iso_timestamp(value):
    return value.isoformat() if hasattr(value, "isoformat") else value


def placeholder_avatar() -> str:
    return f"https://{domain()}/static/avatar.png"


def placeholder_header() -> str:
    return f"https://{domain()}/static/header.png"


class Account(BaseModel):
    id: str
    username: str
    acct: str
    display_name: str
    note: str = ""
    uri: str = ""
    url: str
    avatar: str | None = None
    avatar_static: str | None = None
    header: str | None = None
    header_static: str | None = None
    locked: bool = False
    bot: bool = False
    discoverable: bool | None = None
    created_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    followers_count: int = 0
    following_count: int = 0
    statuses_count: int = 0
    emojis: list[Any] = Field(default_factory=list)
    fields: list[Any] = Field(default_factory=list)
    source: dict[str, Any] | None = None
    resume: Resume | None = None
    organization: OrganizationFacts | None = None
    moved: "Account | None" = None

    @field_serializer("avatar", "avatar_static", when_used="json")
    def pictured(self, avatar: str | None) -> str:
        return avatar or placeholder_avatar()

    @field_serializer("header", "header_static", when_used="json")
    def bannered(self, header: str | None) -> str:
        return header or placeholder_header()

    @classmethod
    def from_actor(cls, actor: dict, *, acct: str, uri: str, url: str, created_at=None) -> "Account":
        username = acct.split("@")[0]

        icon = actor.get("icon", {}).get("url") if isinstance(actor.get("icon"), dict) else None
        image = actor.get("image", {}).get("url") if isinstance(actor.get("image"), dict) else None
        resume = actor.get("resume")

        created = iso_timestamp(created_at if created_at is not None else actor.get("published"))

        return cls(id=account_id_of(uri, acct),
                   username=username,
                   acct=acct,
                   display_name=actor.get("name") or username,
                   note=sanitize_html(actor.get("summary")) or "",
                   uri=uri,
                   url=url,
                   avatar=icon,
                   avatar_static=icon,
                   header=image,
                   header_static=image,
                   locked=actor.get("manuallyApprovesFollowers", False),
                   bot=actor.get("type") == "Service",
                   discoverable=actor.get("discoverable"),
                   fields=property_value_fields(actor.get("attachment")),
                   resume=Resume.model_validate(resume) if resume else None,
                   organization=facts_of(actor),
                   **({"created_at": created} if created is not None else {}))


class Relationship(BaseModel):
    id: str
    following: bool = False
    requested: bool = False
    followed_by: bool = False
    blocking: bool = False
    muting: bool = False
    domain_blocking: bool = False
    endorsed: bool = False
    note: str = ""


def _mention_object(acct: str, url: str) -> dict:
    return {"id": account_id_of(url, acct), "username": acct.split("@")[0], "url": url, "acct": acct}


def mentions_from_tag(tag: list | dict) -> list[dict]:
    return [_mention_object(entry["name"].lstrip("@"), entry.get("href", ""))
            for entry in listed(tag)
            if isinstance(entry, dict) and entry.get("type") == "Mention" and entry.get("name")]


def placeholder_account(actor_url: str) -> Account:
    acct = heuristic_acct(actor_url)
    username = acct.split("@")[0]
    return Account(id="0", username=username, acct=acct, display_name=username, url=actor_url)


def tags_from_tag(tag: list | dict) -> list[dict]:
    return [{"name": entry["name"].lstrip("#"), "url": entry.get("href", "")}
            for entry in listed(tag)
            if isinstance(entry, dict) and entry.get("type") == "Hashtag" and entry.get("name")]


def property_value_fields(attachment) -> list[dict]:
    return [{"name": item["name"], "value": item["value"], "verified_at": None}
            for item in listed(attachment)
            if (isinstance(item, dict) and
                item.get("type") == "PropertyValue" and
                all(isinstance(item.get(key), str) and item[key] for key in ("name", "value")))]


def _href(value) -> str | None:
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        return value.get("href")
    if isinstance(value, list):
        for link in value:
            if isinstance(link, str) and link:
                return link
            if isinstance(link, dict) and link.get("href"):
                return link["href"]
    return None


def _visibility(obj: dict, activity: dict, mentions: list[dict]) -> str:
    def as_list(value) -> list:
        return value if isinstance(value, list) else [] if value is None else [value]

    to = as_list(obj.get("to")) or as_list(activity.get("to"))
    cc = as_list(obj.get("cc")) or as_list(activity.get("cc"))
    if public_collection() in to:
        return "public"
    if public_collection() in cc:
        return "unlisted"
    recipients = (set(to) | set(cc)) - {public_collection()}
    hrefs = {mention["url"] for mention in mentions}
    return ("direct"
            if recipients and recipients <= hrefs else
            "private")


def media_attachments_from_attachment(attachment: list | dict) -> list[dict]:
    def attachment_url(entry: dict) -> str | None:
        return _href(entry.get("url"))

    def entry_of(item):
        def thumbnail_url(entry: dict) -> str | None:
            def shown(value):
                return (value
                        if isinstance(value, str) else
                        value.get("url") or value.get("href")
                        if isinstance(value, dict) else
                        next(filter(None, map(shown, value)), None)
                        if isinstance(value, list) else
                        None)

            return shown(entry.get("preview")) or shown(entry.get("icon"))

        def attachment_type(entry: dict) -> str:
            kind = MediaKind.of(entry.get("mediaType", "")) or MediaKind.named(entry.get("type", ""))

            return kind.mastodon_type if kind else "unknown"

        def build_entry(url, kind, width, height):
            return {"id": url,
                    "type": kind,
                    "mime_type": item.get("mediaType"),
                    "filename": item.get("filename") or item.get("profed:filename"),
                    "url": url,
                    "preview_url": thumbnail_url(item) or (url if kind in ("image", "gifv") else None),
                    "description": item.get("name"),
                    "blurhash": item.get("blurhash"),
                    "meta": {"original": {"width": width, "height": height}} if width or height else None}

        return build_entry(url=attachment_url(item),
                           kind=attachment_type(item),
                           width=item.get("width"),
                           height=item.get("height"))

    return [entry_of(item) for item in listed(attachment) if isinstance(item, dict) and attachment_url(item)]


def preview_card(card: dict) -> dict:
    def ours(found):
        return {"profed": found} if found else {}

    def player(source, width, height):
        return (f'<iframe src="{escape(source, quote=True)}" width="{width}" height="{height}" '
                f'frameborder="0" loading="lazy" referrerpolicy="no-referrer" allowfullscreen></iframe>'
                if source else
                "")

    def kind(value):
        return value if value in ("link", "photo", "video", "rich") else "link"

    return {"url": card.get("canonical_url") or card.get("url", ""),
            "title": card.get("title", ""),
            "description": card.get("description", ""),
            "type": kind(card.get("type")),
            "author_name": card.get("author_name", ""),
            "author_url": card.get("author_url", ""),
            "provider_name": card.get("provider_name", ""),
            "provider_url": card.get("provider_url", ""),
            "html": player(card.get("html_src"), card.get("width", 0), card.get("height", 0)),
            "width": card.get("width", 0),
            "height": card.get("height", 0),
            "image": card.get("thumbnail_url"),
            "embed_url": card.get("video_url", ""),
            "blurhash": None,
            **ours({name: card[name] for name in ("html_src", "icon_url") if card.get(name)})}


class ReplyPreview(BaseModel):
    account: Account
    content: str


class Status(BaseModel):
    id: str
    created_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    in_reply_to_id: str | None = None
    in_reply_to_account_id: str | None = None
    reply_to: ReplyPreview | None = None
    sensitive: bool = False
    spoiler_text: str = ""
    visibility: str = "public"
    language: str | None = None
    uri: str = ""
    url: str = ""
    replies_count: int = 0
    reblogs_count: int = 0
    favourites_count: int = 0
    content: str = ""
    reblog: Any | None = None
    application: Any | None = None
    account: Account
    media_attachments: list[Any] = Field(default_factory=list)
    mentions: list[Any] = Field(default_factory=list)
    tags: list[Any] = Field(default_factory=list)
    emojis: list[Any] = Field(default_factory=list)
    card: Any | None = None
    poll: Any | None = None
    bookmarked: bool = False
    favourited: bool = False
    reblogged: bool = False
    muted: bool = False
    pinned: bool = False
    pleroma: dict[str, Any] = Field(default_factory=dict)
    profed: dict[str, Any] = Field(default_factory=dict)

    @classmethod
    def from_activity(cls, activity: dict, *, status_id: str, account: "Account | None" = None) -> "Status":
        def get_obj(activity):
            o = activity.get("object", {})
            return {} if isinstance(o, str) else o

        def warning(obj):
            summary = obj.get("summary")
            return strip_tags(summary).strip() if isinstance(summary, str) else ""

        def attribution(members: list[str]) -> dict:
            return {"attributed_to": members} if members else {}

        def create_status(cls, status_id, account, activity, obj):
            def built(mentions: list[dict], object_id: str):
                return cls(id=status_id,
                           account=account,
                           created_at=(obj.get("published") or
                                       activity.get("published") or
                                       "1970-01-01T00:00:00.000Z"),
                           in_reply_to_id=_href(obj.get("inReplyTo")),
                           sensitive=obj.get("sensitive") is True,
                           spoiler_text=warning(obj),
                           visibility=_visibility(obj, activity, mentions),
                           uri=object_id,
                           url=_href(obj.get("url")) or object_id,
                           content=obj.get("content", ""),
                           mentions=mentions,
                           tags=tags_from_tag(obj.get("tag", [])),
                           media_attachments=media_attachments_from_attachment(obj.get("attachment", [])),
                           profed=attribution(credited(activity.get("actor", ""), obj.get("attributedTo"))))

            return built(mentions_from_tag(obj.get("tag", [])), obj.get("id") or activity.get("id", ""))

        return create_status(cls=cls,
                             status_id=status_id,
                             account=account or placeholder_account(activity.get("actor", "")),
                             activity=activity,
                             obj=get_obj(activity))


class StatusContext(BaseModel):
    ancestors:   list[Status] = []
    descendants: list[Status] = []


class DiscussionContext(StatusContext):
    profed: dict


class Conversation(BaseModel):
    id:          str
    unread:      bool = False
    accounts:    list[Account] = []
    last_status: Status | None = None


class MediaAttachmentMeta(BaseModel):
    width: int | None = None
    height: int | None = None
    duration: float | None = None


class MediaAttachmentMetadata(BaseModel):
    original: MediaAttachmentMeta | None = None
    small:    MediaAttachmentMeta | None = None


class MediaAttachment(BaseModel):
    id:          str
    type:        str = "image"
    url:         str
    preview_url: str | None = None
    remote_url:  str | None = None
    mime_type:   str | None = None
    filename:    str | None = None
    description: str | None = None
    blurhash:    str | None = None
    meta:        MediaAttachmentMetadata | None = None

