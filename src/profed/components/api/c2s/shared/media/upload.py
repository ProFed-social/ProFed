# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import asyncio
from typing import Callable, NoReturn, Optional

from fastapi import HTTPException, UploadFile

from profed.components.api.config import cfg
from profed.core.media_storage import StoredFile, media_storage
from profed.core.message_bus import message_bus
from profed.identity import acct_from_username
from profed.media.picture import Picture, Unusable, attachment
from profed.media.recording import shareable
from profed.models import ImageMeta, MediaKind, MediaObject
from profed.models.media_object import MediaMeta
from profed.sanitize import strip_tags
from profed.models.mastodon import MediaAttachment, MediaAttachmentMeta, MediaAttachmentMetadata
from .probe import measured
from .storage import storage


def supported_types() -> set[str]:
    return {"image/jpeg",
            "image/png",
            "image/gif",
            "image/webp",
            "video/mp4",
            "audio/x-m4a",
            "video/webm",
            "video/ogg",
            "video/quicktime",
            "audio/mpeg",
            "audio/mp4",
            "audio/ogg",
            "audio/opus",
            "audio/flac",
            "audio/wav",
            "audio/x-wav",
            "application/ogg",
            "application/pdf"}


def visibility_poll() -> float:
    return 0.01


def size_limit(kind: MediaKind) -> int:
    return cfg[f"{kind.value}_size_limit"]


def as_type(content_type: str) -> str:
    return (MediaKind.of(content_type) or MediaKind.document).as_type


def refused(status_code: int, detail: str) -> NoReturn:
    raise HTTPException(status_code=status_code, detail=detail)


async def process_upload(username: str,
                         file: UploadFile,
                         description: Optional[str],
                         person: Optional[str] = None,
                         *,
                         keep_private: bool = False) -> MediaAttachment:
    def content_type() -> str:
        return file.content_type or ""

    def accepted() -> MediaKind:
        return ((MediaKind.of(content_type()) if content_type() in supported_types() else None) or
                refused(422, "unsupported_media_type"))

    def within_limit(data: bytes, kind: MediaKind) -> bytes:
        return data if len(data) <= size_limit(kind) else refused(422, "file_too_large")

    def described(width=None, height=None, duration=None) -> MediaAttachmentMetadata:
        def fitted(wide: int, high: int, edge: int) -> MediaAttachmentMeta:
            return (MediaAttachmentMeta(width=edge, height=round(high * edge / wide))
                    if wide >= high else
                    MediaAttachmentMeta(width=round(wide * edge / high), height=edge))

        return MediaAttachmentMetadata(original=MediaAttachmentMeta(width=width,
                                                                    height=height,
                                                                    duration=duration),
                                       small=(fitted(width, height, cfg["preview_dimension"])
                                              if width and height else
                                              None))

    async def probed(file_id: str, data: bytes, kind: MediaKind):
        async def with_poster(metadata, poster: Optional[bytes]):
            if poster is not None:
                await media_storage().add_variant(file_id, "small", poster, "image/jpeg")

            return metadata, None if poster is None else media_storage().url_for(file_id, "small")

        return await with_poster(*(await measured(data, kind, content_type())))

    def shaped(metadata) -> Optional[MediaAttachmentMetadata]:
        def from_measures(measures: dict) -> Optional[MediaAttachmentMetadata]:
            return (described(measures.get("width"), measures.get("height"), measures.get("duration"))
                    if measures.get("width") or measures.get("duration") else
                    None)

        return from_measures(metadata.model_dump())

    def mastodon_type(kind: MediaKind, stored_type: str) -> str:
        return "gifv" if stored_type == "image/gif" else kind.mastodon_type

    async def visible(file_id: str) -> None:
        async def readable() -> None:
            while not await (await storage()).owned_by([file_id], acct_from_username(username)):
                await asyncio.sleep(visibility_poll())

        try:
            await asyncio.wait_for(readable(), cfg["media_visible_timeout"])
        except TimeoutError:
            refused(503, "attachment_not_ready")

    async def announced(stored: StoredFile,
                        kind: MediaKind,
                        metadata: Optional[MediaMeta],
                        preview_url: Optional[str]) -> MediaAttachment:
        async with message_bus().topic("media").publish() as publish:
            await publish(event_type="uploaded",
                          object_id=stored.file_id,
                          payload=MediaObject(url=stored.url,
                                              content_type=stored.content_type,
                                              size=stored.size,
                                              uploader=acct_from_username(username),
                                              person=person,
                                              filename=file.filename or None,
                                              description=strip_tags(description),
                                              metadata=metadata).model_dump(exclude_none=True))

        await visible(stored.file_id)

        return MediaAttachment(id=stored.file_id,
                               type=mastodon_type(kind, stored.content_type),
                               url=stored.url,
                               preview_url=preview_url,
                               mime_type=stored.content_type,
                               filename=file.filename or None,
                               description=strip_tags(description),
                               meta=shaped(metadata) if metadata else None)

    async def cleaned(clean: Callable, *arguments):
        try:
            return await asyncio.to_thread(clean, *arguments, keep_private=keep_private)
        except Unusable as unusable:
            refused(422, str(unusable))

    async def picture(data: bytes) -> MediaAttachment:
        async def kept(chosen: Picture) -> MediaAttachment:
            stored = await media_storage().store(chosen.data, chosen.content_type)
            return await announced(stored,
                                   MediaKind.image,
                                   ImageMeta(width=chosen.width, height=chosen.height),
                                   media_storage().url_for(stored.file_id))

        return await kept(await cleaned(attachment, data))

    async def unchanged(data: bytes, kind: MediaKind) -> MediaAttachment:
        stored = await media_storage().store(data, content_type())
        return await announced(stored, kind, *(await probed(stored.file_id, data, kind)))

    async def recording(data: bytes, kind: MediaKind) -> MediaAttachment:
        return await unchanged(await cleaned(shareable, data, content_type()), kind)

    async def taken(kind: MediaKind) -> MediaAttachment:
        data = within_limit(await file.read(), kind)
        return await (picture(data)
                      if kind is MediaKind.image else
                      unchanged(data, kind)
                      if kind is MediaKind.document else
                      recording(data, kind))

    return await taken(accepted())

