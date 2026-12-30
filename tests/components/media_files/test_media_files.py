# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import logging
from unittest.mock import AsyncMock, patch

import pytest

from profed.components import media_files
from profed.components.media_files import removal


async def announced(bus, event_type: str, file_id: str, payload: dict) -> None:
    async with bus.topic("media").publish() as publish:
        await publish(event_type=event_type, object_id=file_id, payload=payload)


async def uploaded(bus, storage) -> str:
    stored = await storage.store(b"film", "video/mp4")
    await storage.add_variant(stored.file_id, "small", b"poster", "image/jpeg")
    await announced(bus, "uploaded", stored.file_id, {"url": stored.url, "content_type": "video/mp4", "size": 4})

    return stored.file_id


@pytest.mark.asyncio
async def test_a_deleted_file_leaves_the_disk_with_its_variants(fake_bus, fake_media_storage):
    kept, gone = [await uploaded(fake_bus, fake_media_storage) for _ in range(2)]
    await announced(fake_bus, "deleted", gone, {})

    await removal.handle_events()

    assert fake_media_storage.names() == [kept, f"{kept}_small"]


@pytest.mark.asyncio
async def test_a_file_that_cannot_be_deleted_does_not_stop_the_others(fake_bus, fake_media_storage, caplog):
    stubborn, gone = [await uploaded(fake_bus, fake_media_storage) for _ in range(2)]
    delete = fake_media_storage.delete

    async def refusing(file_id: str) -> None:
        if file_id == stubborn:
            raise PermissionError("not yours")
        await delete(file_id)

    for file_id in (stubborn, gone):
        await announced(fake_bus, "deleted", file_id, {})

    with patch.object(fake_media_storage, "delete", refusing), caplog.at_level(logging.ERROR):
        await removal.handle_events()

    assert fake_media_storage.names() == [stubborn, f"{stubborn}_small"]
    assert stubborn in caplog.text and "not yours" in caplog.text


@pytest.mark.asyncio
async def test_the_component_opens_the_storage_before_it_reads():
    steps = []

    with patch.object(media_files, "init_media_storage", AsyncMock(side_effect=lambda: steps.append("storage"))), \
         patch.object(media_files, "handle_events", AsyncMock(side_effect=lambda: steps.append("events"))):
        await media_files.MediaFiles({}, lambda: steps.append("ready"))

    assert steps == ["storage", "ready", "events"]

