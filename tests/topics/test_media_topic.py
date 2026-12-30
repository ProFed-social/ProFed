# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import pytest

from profed.topics.media_topic import validate_media_event, validate_media_snapshot_item


UPLOADED = {"url": "https://example.com/media/ab/abc123",
            "content_type": "image/jpeg",
            "size": 45678,
            "uploader": "alice@example.com"}


def test_valid_uploaded_event_returns_payload():
    payload = validate_media_event("uploaded", UPLOADED)

    assert payload is not None
    assert payload["size"] == 45678
    assert payload["uploader"] == "alice@example.com"


def test_valid_deleted_event_returns_empty_payload():
    assert validate_media_event("deleted", {}) == {}


@pytest.mark.parametrize("payload", [{"description": "A chart"},
                                     {"description": None},
                                     {"description": "A chart", "person": "alice"}])
def test_a_description_is_a_text_or_nothing(payload):
    assert validate_media_event("described", payload) == payload


@pytest.mark.parametrize("payload", [{}, {"person": "alice"}, {"description": 7}, {"description": ["A chart"]}])
def test_anything_else_is_no_description(payload):
    assert validate_media_event("described", payload) is None


def test_valid_variants_added_event_returns_payload():
    variants = {"small": {"url": "https://example.com/media/ab/abc123_small",
                          "width": 80,
                          "height": 80,
                          "content_type": "image/jpeg"}}

    assert validate_media_event("variants_added", variants) == variants


def test_uploaded_missing_required_field_returns_none():
    bad = {k: v for k, v in UPLOADED.items() if k != "size"}

    assert validate_media_event("uploaded", bad) is None


def test_uploaded_non_integer_size_returns_none():
    bad = {**UPLOADED, "size": "45678"}

    assert validate_media_event("uploaded", bad) is None


@pytest.mark.parametrize("payload", [{"file_id": "x"}, {"person": "alice", "file_id": "x"}])
def test_deleted_with_other_fields_returns_none(payload):
    assert validate_media_event("deleted", payload) is None


def test_deleted_may_name_who_did_it_for_an_organization():
    assert validate_media_event("deleted", {"person": "alice"}) == {"person": "alice"}


@pytest.mark.parametrize("person", ["", None, 7, ["alice"]])
def test_deleted_with_something_that_is_no_name_returns_none(person):
    assert validate_media_event("deleted", {"person": person}) is None


def test_variants_added_missing_field_in_variant_returns_none():
    bad = {"small": {"url": "u", "width": 80}}

    assert validate_media_event("variants_added", bad) is None


def test_variants_added_non_dict_variant_returns_none():
    bad = {"small": "not a dict"}

    assert validate_media_event("variants_added", bad) is None


def test_unknown_event_type_returns_none():
    assert validate_media_event("processed", {}) is None


def test_non_dict_payload_returns_none():
    assert validate_media_event("uploaded", "not a dict") is None


def test_valid_snapshot_item_returns_item():
    item = {"file_id": "abc123", "url": "https://example.com"}

    assert validate_media_snapshot_item(item) == item


def test_snapshot_item_without_file_id_returns_none():
    assert validate_media_snapshot_item({"url": "x"}) is None


def test_uploaded_c2s_shape_with_metadata_passes():
    c2s = {**UPLOADED, "metadata": {"kind": "image", "width": 1200, "height": 800}}

    result = validate_media_event("uploaded", c2s)

    assert result is not None
    assert result["metadata"]["width"] == 1200
    assert result["metadata"]["height"] == 800


def test_uploaded_rejects_unknown_extra_fields():
    bad = {**UPLOADED, "preview_url": "https://example.com/media/ab/abc123_small"}
    assert validate_media_event("uploaded", bad) is None


def test_an_upload_for_an_organization_keeps_the_person():
    assert validate_media_event("uploaded", {**UPLOADED, "person": "alice"}) == {**UPLOADED, "person": "alice"}


def test_an_upload_names_its_person_by_name():
    assert validate_media_event("uploaded", {**UPLOADED, "person": 7}) is None

