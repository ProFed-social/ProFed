# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import io
from contextlib import contextmanager

import pytest
from PIL import Image
from fastapi import HTTPException
from unittest.mock import AsyncMock, Mock, patch
from profed.models import AudioMeta, DocumentMeta, VideoMeta
from profed.components.api.c2s.shared.media import upload
from profed.components.api.c2s.shared.media.upload import process_upload
from profed.media.picture import Unusable

from _fakes.pictures import encoded, halves, needs_exiftool, personal, tag, tagged
from _fakes.recordings import content_types, found, located, needs_recorder, position, recorded


VIDEO_META = VideoMeta(width=1920, height=1080, duration=12.5)
AUDIO_META = AudioMeta(duration=2.5)
DOCUMENT_META = DocumentMeta(pages=12, width=794, height=1123)


@contextmanager
def _measured(metadata, poster=None):
    with (patch.object(upload, "measured", AsyncMock(return_value=(metadata, poster))),
          patch.object(upload, "shareable", lambda data, *_, **__: data)):
        yield


def _png(width=800, height=600) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (width, height), (40, 90, 120)).save(buffer, format="PNG")

    return buffer.getvalue()


def _file(data=None, content_type="image/png", filename="picture.png"):
    async def read():
        return _png() if data is None else data

    upload = Mock()
    upload.content_type = content_type
    upload.filename = filename
    upload.read = read

    return upload


@pytest.fixture
def uploading(api_config, fake_bus, fake_media_storage):
    return fake_bus


@pytest.mark.asyncio
async def test_the_alt_text_travels_with_the_uploaded_object(uploading):
    await process_upload("alice", _file(), "Ein Diagramm")

    published = uploading.topic("media").published
    assert published[0]["event_type"] == "uploaded"
    assert published[0]["payload"]["description"] == "Ein Diagramm"


@pytest.mark.asyncio
async def test_the_alt_text_comes_back_on_the_attachment(uploading):
    attachment = await process_upload("alice", _file(), "Ein Diagramm")

    assert attachment.description == "Ein Diagramm"


@pytest.mark.asyncio
async def test_markup_in_the_alt_text_is_stripped_before_it_is_stored(uploading):
    await process_upload("alice", _file(), "<b>fett</b><script>steal()</script>")

    assert "<" not in uploading.topic("media").published[0]["payload"]["description"]


@pytest.mark.asyncio
async def test_an_upload_without_an_alt_text_carries_none(uploading):
    await process_upload("alice", _file(), None)

    assert "description" not in uploading.topic("media").published[0]["payload"]


@pytest.mark.asyncio
async def test_the_dimensions_travel_with_the_uploaded_object(uploading):
    await process_upload("alice", _file(_png(1920, 1080)), None)

    assert uploading.topic("media").published[0]["payload"]["metadata"] == {"kind": "image",
                                                                            "width": 1920,
                                                                            "height": 1080}


@pytest.mark.asyncio
async def test_a_type_we_cannot_handle_is_refused(uploading):
    with pytest.raises(HTTPException) as refused:
        await process_upload("alice", _file(b"data", "application/zip", "bundle.zip"), None)

    assert refused.value.status_code == 422
    assert refused.value.detail == "unsupported_media_type"


@pytest.mark.asyncio
async def test_a_file_over_the_limit_of_its_kind_is_refused(uploading, api_config):
    too_large = b"x" * (api_config["api"]["image_size_limit"] + 1)

    with pytest.raises(HTTPException) as refused:
        await process_upload("alice", _file(too_large), None)

    assert refused.value.detail == "file_too_large"


@pytest.mark.asyncio
async def test_each_kind_is_measured_against_its_own_limit(uploading, api_config):
    beyond_images = b"x" * (api_config["api"]["image_size_limit"] + 1)

    with _measured(VIDEO_META):
        attachment = await process_upload("alice", _file(beyond_images, "video/mp4", "clip.mp4"), None)

    assert attachment.type == "video"


@pytest.mark.asyncio
async def test_a_video_is_announced_as_a_video_with_its_dimensions(uploading):
    with _measured(VIDEO_META, b"poster"):
        attachment = await process_upload("alice", _file(b"clip", "video/mp4", "clip.mp4"), None)

    assert attachment.type == "video"
    assert attachment.mime_type == "video/mp4"
    assert (attachment.meta.original.width, attachment.meta.original.height) == (1920, 1080)


@pytest.mark.asyncio
async def test_a_video_carries_its_duration_on_the_attachment(uploading):
    with _measured(VIDEO_META, b"poster"):
        attachment = await process_upload("alice", _file(b"clip", "video/mp4", "clip.mp4"), None)

    assert attachment.meta.original.duration == 12.5


@pytest.mark.asyncio
async def test_the_poster_of_a_video_becomes_its_preview(uploading, fake_media_storage):
    with _measured(VIDEO_META, b"poster"):
        attachment = await process_upload("alice", _file(b"clip", "video/mp4", "clip.mp4"), None)

    assert attachment.preview_url.endswith("_small")
    assert await fake_media_storage.retrieve(f"{attachment.id}_small") == b"poster"


@pytest.mark.asyncio
async def test_a_video_metadata_travels_with_the_uploaded_object(uploading):
    with _measured(VIDEO_META):
        await process_upload("alice", _file(b"clip", "video/mp4", "clip.mp4"), None)

    assert uploading.topic("media").published[0]["payload"]["metadata"] == {"kind": "video",
                                                                            "width": 1920,
                                                                            "height": 1080,
                                                                            "duration": 12.5}


@pytest.mark.asyncio
async def test_a_video_we_cannot_measure_is_still_accepted(uploading):
    with _measured(None):
        attachment = await process_upload("alice", _file(b"clip", "video/mp4", "clip.mp4"), None)

    assert attachment.type == "video"
    assert attachment.meta is None
    assert "metadata" not in uploading.topic("media").published[0]["payload"]


@pytest.mark.asyncio
async def test_an_audio_file_is_announced_as_audio_with_its_duration(uploading):
    with _measured(AUDIO_META):
        attachment = await process_upload("alice", _file(b"tone", "audio/mpeg", "tone.mp3"), None)

    assert attachment.type == "audio"
    assert attachment.meta.original.duration == 2.5


@pytest.mark.asyncio
async def test_an_audio_file_gets_no_preview_image(uploading):
    with _measured(AUDIO_META):
        attachment = await process_upload("alice", _file(b"tone", "audio/mpeg", "tone.mp3"), None)

    assert attachment.preview_url is None


@pytest.mark.asyncio
async def test_a_pdf_is_announced_as_unknown_to_mastodon_but_names_its_type(uploading):
    with _measured(DOCUMENT_META):
        attachment = await process_upload("alice", _file(b"%PDF", "application/pdf", "report.pdf"), None)

    assert attachment.type == "unknown"
    assert attachment.mime_type == "application/pdf"


@pytest.mark.asyncio
async def test_a_pdf_keeps_the_size_of_its_pages_on_the_attachment(uploading):
    with _measured(DOCUMENT_META):
        attachment = await process_upload("alice", _file(b"%PDF", "application/pdf", "report.pdf"), None)

    assert (attachment.meta.original.width, attachment.meta.original.height) == (794, 1123)


@pytest.mark.asyncio
async def test_a_pdf_gets_no_rendered_preview(uploading, fake_media_storage):
    with _measured(DOCUMENT_META):
        attachment = await process_upload("alice", _file(b"%PDF", "application/pdf", "report.pdf"), None)

    assert attachment.preview_url is None


@pytest.mark.asyncio
async def test_a_pdf_we_cannot_measure_keeps_its_page_count(uploading):
    pages_only = DocumentMeta(pages=7)

    with _measured(pages_only):
        attachment = await process_upload("alice", _file(b"%PDF", "application/pdf", "report.pdf"), None)

    assert attachment.meta is None
    assert uploading.topic("media").published[0]["payload"]["metadata"]["pages"] == 7


@pytest.mark.asyncio
async def test_the_filename_travels_with_the_uploaded_object(uploading):
    with _measured(DOCUMENT_META):
        attachment = await process_upload("alice", _file(b"%PDF", "application/pdf", "Jahresbericht.pdf"), None)

    assert attachment.filename == "Jahresbericht.pdf"
    assert uploading.topic("media").published[0]["payload"]["filename"] == "Jahresbericht.pdf"


@pytest.mark.asyncio
async def test_an_upload_without_a_filename_carries_none(uploading):
    attachment = await process_upload("alice", _file(filename=""), None)

    assert attachment.filename is None
    assert "filename" not in uploading.topic("media").published[0]["payload"]


@pytest.mark.asyncio
async def test_an_animated_gif_keeps_the_mastodon_name_for_it(uploading):
    frames = io.BytesIO()
    Image.new("P", (10, 10)).save(frames, format="GIF", save_all=True, append_images=[Image.new("P", (10, 10))])

    attachment = await process_upload("alice", _file(frames.getvalue(), "image/gif", "loop.gif"), None)

    assert attachment.type == "gifv"


@pytest.mark.asyncio
@pytest.mark.parametrize("content_type, filename", [("application/ogg", "tone.ogg"), ("audio/x-m4a", "tone.m4a")])
async def test_the_names_browsers_really_send_for_audio_are_accepted(uploading, content_type, filename):
    with _measured(AUDIO_META):
        attachment = await process_upload("alice", _file(b"tone", content_type, filename), None)

    assert attachment.type == "audio"
    assert attachment.mime_type == content_type


@pytest.mark.asyncio
async def test_an_upload_for_an_organization_records_the_person(uploading):
    await process_upload("amce_", _file(), None, person="alice")

    payload = uploading.topic("media").published[0]["payload"]
    assert (payload["uploader"], payload["person"]) == ("amce_@example.com", "alice")


@pytest.mark.asyncio
async def test_an_upload_for_oneself_records_nobody_else(uploading):
    await process_upload("alice", _file(), None)

    assert "person" not in uploading.topic("media").published[0]["payload"]


def stored_picture(storage) -> tuple[bytes, str]:
    [(data, content_type)] = storage._files.values()
    return data, content_type


@needs_exiftool()
@pytest.mark.parametrize("wishes, kept", [({}, False),
                                          ({"keep_private": False}, False),
                                          ({"keep_private": True}, True)])
async def test_the_position_is_stored_only_on_request(uploading, fake_media_storage, wishes, kept):
    await process_upload("alice",
                         _file(tagged(encoded(halves()), *personal()), "image/jpeg", "lake.jpg"),
                         None,
                         **wishes)

    data, _ = stored_picture(fake_media_storage)
    assert (tag(data, "GPSLatitude") != "", tag(data, "LensSerialNumber") != "") == (kept, kept)
    assert tag(data, "Copyright") == "CC BY Ann"


@needs_exiftool()
async def test_the_event_and_the_answer_describe_what_was_stored(uploading, fake_media_storage):
    turned = tagged(encoded(halves()), "-n", "-Orientation=6", *personal())
    answer = await process_upload("alice", _file(turned, "image/jpeg", "tower.jpg"), None)

    payload = uploading.topic("media").published[0]["payload"]
    assert (payload["metadata"]["width"], payload["metadata"]["height"]) == (300, 600)
    assert answer.model_dump(exclude_none=True)["meta"]["original"] == {"width": 300, "height": 600}
    assert payload["size"] == len(stored_picture(fake_media_storage)[0]) != len(turned)


async def test_a_picture_is_announced_as_what_it_is(uploading, fake_media_storage):
    answer = await process_upload("alice", _file(encoded(halves(), "WEBP"), "image/png", "chart.png"), None)

    assert uploading.topic("media").published[0]["payload"]["content_type"] == "image/webp"
    assert (answer.mime_type, stored_picture(fake_media_storage)[1]) == ("image/webp", "image/webp")


@pytest.mark.parametrize("data, reason", [(b"no picture", "unsupported_media_type"),
                                          (encoded(halves(), "PNG")[:-200], "invalid_image")])
async def test_what_is_no_picture_is_refused_before_anything_is_stored(uploading, fake_media_storage, data, reason):
    with pytest.raises(HTTPException) as refused:
        await process_upload("alice", _file(data), None)

    assert (refused.value.status_code, refused.value.detail) == (422, reason)
    assert (fake_media_storage._files, uploading.topic("media").published) == ({}, [])


@needs_recorder()
@pytest.mark.parametrize("suffix", ["mp4", "webm", "mp3"])
@pytest.mark.parametrize("wishes, kept", [({}, False), ({"keep_private": True}, True)])
async def test_the_position_of_a_recording_is_stored_only_on_request(uploading,
                                                                     fake_media_storage,
                                                                     suffix,
                                                                     wishes,
                                                                     kept):
    source = recorded(suffix, *located())
    answer = await process_upload("alice", _file(source, content_types()[suffix], f"lake.{suffix}"), None, **wishes)

    data = await fake_media_storage.retrieve(answer.id)
    assert (position(data) != "", data == source) == (kept, kept)
    assert found(data, "Title") == "Lake"
    assert uploading.topic("media").published[0]["payload"]["size"] == len(data)
    assert 0.3 < answer.model_dump()["meta"]["original"]["duration"] < 0.6


async def test_a_recording_that_cannot_be_checked_is_refused_before_anything_is_stored(uploading, fake_media_storage):
    with patch.object(upload, "shareable", Mock(side_effect=Unusable("invalid_recording"))):
        with pytest.raises(HTTPException) as refused:
            await process_upload("alice", _file(b"film", "video/mp4", "film.mp4"), None)

    assert (refused.value.status_code, refused.value.detail) == (422, "invalid_recording")
    assert (fake_media_storage._files, uploading.topic("media").published) == ({}, [])


async def test_a_document_is_stored_as_it_came(uploading, fake_media_storage):
    with (patch.object(upload, "measured", AsyncMock(return_value=(DOCUMENT_META, None))),
          patch.object(upload, "shareable", Mock(side_effect=AssertionError("no recording")))):
        await process_upload("alice", _file(b"%PDF", "application/pdf", "report.pdf"), None)

    assert stored_picture(fake_media_storage) == (b"%PDF", "application/pdf")

