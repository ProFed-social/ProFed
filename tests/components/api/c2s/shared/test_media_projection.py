# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from datetime import datetime, timezone

import pytest

from profed.components.api.c2s.shared.media import projection
from profed.components.api.c2s.shared.media import storage as storage_module


UPLOADED = {"url": "https://cdn.example.com/ab/abc123",
            "content_type": "image/jpeg",
            "size": 4711,
            "uploader": "alice@example.com",
            "description": "Ein Diagramm",
            "metadata": {"kind": "image", "width": 1920, "height": 1080}}


def arrival() -> datetime:
    return datetime(2026, 12, 30, 10, tzinfo=timezone.utc)


class FakeStorage:
    def __init__(self):
        self.rows = {}

    async def insert(self, file_id, **columns):
        self.rows[file_id] = columns

    async def add_variants(self, file_id, variants):
        self.rows[file_id]["variants"] = self.rows[file_id].get("variants", []) + variants

    async def describe(self, file_id, description):
        self.rows[file_id]["description"] = description

    async def delete(self, file_id):
        self.rows.pop(file_id, None)


@pytest.fixture
def store():
    backup = storage_module._instance
    storage_module._instance = FakeStorage()

    yield storage_module._instance

    storage_module._instance = backup


@pytest.mark.asyncio
async def test_an_uploaded_object_is_kept_with_its_dimensions(store):
    await projection.uploaded("abc123", UPLOADED, arrival())

    assert store.rows["abc123"]["width"] == 1920
    assert store.rows["abc123"]["height"] == 1080


@pytest.mark.asyncio
async def test_the_alt_text_reaches_the_stored_row(store):
    await projection.uploaded("abc123", UPLOADED, arrival())

    assert store.rows["abc123"]["description"] == "Ein Diagramm"


@pytest.mark.asyncio
async def test_an_object_without_an_alt_text_keeps_none(store):
    await projection.uploaded("abc123", {k: v for k, v in UPLOADED.items() if k != "description"}, arrival())

    assert store.rows["abc123"]["description"] is None


@pytest.mark.asyncio
async def test_an_object_without_dimensions_keeps_none(store):
    await projection.uploaded("abc123", {k: v for k, v in UPLOADED.items() if k != "metadata"}, arrival())

    assert store.rows["abc123"]["width"] is None
    assert store.rows["abc123"]["height"] is None


@pytest.mark.asyncio
async def test_a_snapshot_item_takes_the_same_route(store):
    await projection.uploaded_snapshot(dict(UPLOADED, file_id="abc123"))

    assert store.rows["abc123"]["description"] == "Ein Diagramm"


@pytest.mark.asyncio
async def test_a_deleted_object_is_gone(store):
    await projection.uploaded("abc123", UPLOADED, arrival())

    await projection.deleted("abc123", {}, arrival())

    assert "abc123" not in store.rows


@pytest.mark.asyncio
async def test_an_upload_keeps_the_time_of_its_event(store):
    await projection.uploaded("abc123", UPLOADED, arrival())

    assert store.rows["abc123"]["uploaded_at"] == arrival()


@pytest.mark.asyncio
async def test_the_names_of_the_variants_are_collected(store):
    await projection.uploaded("abc123", UPLOADED, arrival())
    await projection.variants_added("abc123", {"small": {}, "large": {}}, arrival())
    await projection.variants_added("abc123", {"wide": {}}, arrival())

    assert store.rows["abc123"]["variants"] == ["large", "small", "wide"]


@pytest.mark.asyncio
async def test_the_projection_follows_every_event_about_a_file(store, fake_bus):
    small = {"url": "https://cdn.example.com/ab/abc123_small", "width": 80, "height": 80, "content_type": "image/jpeg"}
    fake_bus.topic("media").messages = [(1, "uploaded", "abc123", arrival(), UPLOADED),
                                        (2, "uploaded", "def456", arrival(), UPLOADED),
                                        (3, "variants_added", "abc123", arrival(), {"small": small}),
                                        (4, "described", "abc123", arrival(), {"description": "Ein Balken"}),
                                        (5, "deleted", "def456", arrival(), {})]

    await projection.handle_events()

    assert [(file_id, row["uploaded_at"], row["variants"], row["description"])
            for file_id, row in store.rows.items()] == \
           [("abc123", arrival(), ["small"], "Ein Balken")]

