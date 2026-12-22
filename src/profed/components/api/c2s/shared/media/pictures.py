# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import asyncio
import logging
import re
from typing import Awaitable, Callable, Coroutine, NoReturn, Optional

from fastapi import HTTPException
from starlette.datastructures import UploadFile

from profed.components.api.c2s.shared.media.upload import size_limit
from profed.core.media_storage import media_storage
from profed.core.message_bus import message_bus
from profed.identity import acct_from_username
from profed.media import scale_image
from profed.media.picture import Crop, Picture, Unusable, prepared
from profed.models import ImageMeta, MediaKind, MediaObject, MediaReference


logger = logging.getLogger(__name__)


def variants_of() -> dict[str, dict[str, dict[str, int]]]:
    return {"avatar": {"large": {"width": 400, "height": 400}, "small": {"width": 80, "height": 80}},
            "header": {"wide": {"width": 1500}}}


def shapes() -> dict[str, dict]:
    return {"avatar": {"ratio": 1, "centered": True}, "header": {"ratio": 3}}


def refused(detail: str) -> NoReturn:
    raise HTTPException(status_code=422, detail=detail)


async def submitted(form) -> dict[str, Optional[Picture]]:
    def switched(name: str) -> bool:
        return str(form.get(name, "")).strip().lower() in ("true", "1", "on", "yes")

    def crop(kind: str) -> Optional[Crop]:
        def measured(left: int, top: int, width: int, *seen: int) -> Crop:
            return Crop(left, top, width, (seen[0], seen[1]) if seen else None)

        def parsed(text: str) -> Optional[Crop]:
            return (None
                    if not text else
                    measured(*map(int, text.split(",")))
                    if re.fullmatch(r"\d{1,6}(,\d{1,6}){2}((,\d{1,6}){2})?", text) else
                    refused("invalid_crop"))

        return parsed(str(form.get(f"profed_{kind}_crop", "")).replace(" ", ""))

    def chosen(kind: str) -> bool:
        return isinstance(form.get(kind), UploadFile) and bool(form[kind].filename or form[kind].size)

    def within_limit(data: bytes) -> bytes:
        return data if len(data) <= size_limit(MediaKind.image) else refused("file_too_large")

    async def picture(kind: str) -> Picture:
        try:
            return await asyncio.to_thread(prepared,
                                           within_limit(await form[kind].read()),
                                           **shapes()[kind],
                                           crop=crop(kind),
                                           keep_private=switched(f"profed_{kind}_keep_private"))
        except Unusable as unusable:
            refused(str(unusable))

    return {**{kind: None for kind in variants_of() if switched(f"profed_remove_{kind}")},
            **{kind: await picture(kind) for kind in variants_of() if chosen(kind)}}


async def stored(pictures: dict[str, Optional[Picture]], username: str, **recorded: str) -> dict[str, Optional[dict]]:
    async def reference(picture: Picture) -> dict:
        file = await media_storage().store(picture.data, picture.content_type)

        async with message_bus().topic("media").publish() as publish:
            await publish(event_type="uploaded",
                          object_id=file.file_id,
                          payload=MediaObject(url=file.url,
                                              content_type=picture.content_type,
                                              size=file.size,
                                              uploader=acct_from_username(username),
                                              metadata=ImageMeta(width=picture.width, height=picture.height),
                                              **recorded).model_dump(exclude_none=True))

        return MediaReference(media_id=file.file_id).model_dump(mode="json")

    return {kind: await reference(picture) if picture is not None else None for kind, picture in pictures.items()}


def shown(references: dict[str, Optional[dict]]) -> dict[str, Optional[str]]:
    return {key: media_storage().url_for(reference["media_id"]) if reference is not None else None
            for kind, reference in references.items()
            for key in (kind, f"{kind}_static")}


async def scaled(kind: str, media_id: str, report: Callable[[dict], Awaitable]) -> None:
    async def finished(variant: str, size: dict[str, int]) -> Optional[str]:
        try:
            await scale_image(media_id, variant, **size)
            return variant
        except Exception as exc:
            logger.warning("Could not scale %s of %s: %s", variant, media_id, exc)
            return None

    async def reported(variants: list[str]) -> None:
        if variants:
            await report({"media_id": media_id, "variants": variants})

    await reported([variant
                    for variant in await asyncio.gather(*(finished(variant, size)
                                                          for variant, size in variants_of()[kind].items()))
                    if variant is not None])


def background() -> Callable[[Coroutine, str], None]:
    running: set[asyncio.Task] = set()

    def started(work: Coroutine, name: str) -> None:
        def held(task: asyncio.Task) -> None:
            running.add(task)
            task.add_done_callback(running.discard)

        held(asyncio.create_task(work, name=name))

    return started


in_background = background()


def scaled_later(references: dict[str, Optional[dict]], report: Callable[[dict], Awaitable]) -> None:
    for kind, reference in references.items():
        if reference is not None:
            in_background(scaled(kind, reference["media_id"], report), f"scale:{kind}:{reference['media_id']}")

