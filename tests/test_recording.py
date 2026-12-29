# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import subprocess
from unittest.mock import Mock, patch

import pytest

from profed.media import recording
from profed.media.picture import Unusable
from profed.media.recording import shareable

from _fakes.pictures import tagged
from _fakes.recordings import (content_types,
                               flown,
                               found,
                               located,
                               manifest,
                               needs_encoder,
                               needs_recorder,
                               position,
                               recorded,
                               seen_and_heard)


def without(*missing: str):
    run = subprocess.run

    def restricted(command, **options):
        if command[0] in missing:
            raise FileNotFoundError(command[0])
        return run(command, **options)

    return patch.object(subprocess, "run", restricted)


@needs_recorder()
@pytest.mark.parametrize("suffix", sorted(set(content_types()) - {"wav"}))
def test_the_position_goes_and_everything_else_stays(suffix):
    source = recorded(suffix, *located())
    cleaned = shareable(source, content_types()[suffix])

    assert (position(source) != "", position(cleaned)) == (True, "")
    assert (found(source, "Title").split()[0], found(source, "Copyright").splitlines()[0]) == ("Lake", "CC BY Ann")
    assert found(cleaned, "Title", "Copyright", "MIMEType") == found(source, "Title", "Copyright", "MIMEType")
    assert seen_and_heard(cleaned) == seen_and_heard(source)


@needs_recorder()
@pytest.mark.parametrize("suffix", sorted(content_types()))
def test_a_recording_without_a_position_stays_as_it_is(suffix):
    assert shareable(recorded(suffix), content_types()[suffix]) == recorded(suffix)


@needs_recorder()
def test_position_and_serial_number_of_a_phone_go():
    source = tagged(recorded("mov"),
                    "-Keys:GPSCoordinates=47.41, 8.54, 400",
                    "-UserData:GPSCoordinates=47.41, 8.54, 400",
                    "-XMP-exif:GPSLatitude=47.41",
                    "-XMP-aux:SerialNumber=4711",
                    "-Keys:Model=Phone")
    cleaned = shareable(source, "video/quicktime")

    assert (position(source) != "", position(cleaned)) == (True, "")
    assert (found(cleaned, "Model"), found(cleaned, "Title")) == ("Phone", "Lake")


@needs_recorder()
def test_a_serial_number_alone_goes_as_well():
    source = tagged(recorded("mp4"), "-XMP-aux:SerialNumber=4711")

    assert (position(source), position(shareable(source, "video/mp4"))) == ("4711", "")


@needs_recorder()
def test_a_place_that_somebody_wrote_down_stays():
    source = tagged(recorded("mp4"), "-XMP-iptcCore:Location=Bellevue")

    assert shareable(source, "video/mp4") == source


@needs_recorder()
@needs_encoder("mov_text")
def test_the_track_of_a_flight_goes_and_the_film_stays():
    cleaned = shareable(flown(), "video/quicktime")

    assert (position(flown()) != "", position(cleaned)) == (True, "")
    assert found(cleaned, "Title", "MIMEType").split() == ["Lake", "video/quicktime"]
    assert seen_and_heard(cleaned) == seen_and_heard(flown())


@needs_recorder()
@pytest.mark.parametrize("suffix", ["mp4", "webm"])
def test_the_file_stays_untouched_on_request(suffix):
    source = recorded(suffix, *located())

    assert shareable(source, content_types()[suffix], keep_private=True) == source


@needs_recorder()
@pytest.mark.parametrize("suffix", sorted(content_types()))
def test_without_exiftool_only_picture_and_sound_remain(suffix):
    source = recorded(suffix, *located())

    with without("exiftool"):
        cleaned = shareable(source, content_types()[suffix])

    assert (position(cleaned), found(cleaned, "Title")) == ("", "")
    assert found(cleaned, "MIMEType") == found(source, "MIMEType")
    assert seen_and_heard(cleaned) == seen_and_heard(source)


@needs_recorder()
def test_a_position_that_neither_tool_can_take_out_costs_the_other_metadata():
    source = recorded("webm", "-metadata", "GPSLatitude=47.41")

    cleaned = shareable(source, "video/webm")

    assert (position(source), position(cleaned), found(cleaned, "Title")) == ("47.41", "", "")


@needs_recorder()
def test_without_ffmpeg_a_phone_video_is_cleaned_and_a_browser_recording_refused():
    phone, browser = recorded("mp4", *located()), recorded("webm", *located())

    with without("ffmpeg"):
        assert position(shareable(phone, "video/mp4")) == ""
        with pytest.raises(Unusable, match="invalid_recording"):
            shareable(browser, "video/webm")


@needs_recorder()
def test_a_position_that_nobody_can_take_out_is_not_sent():
    with patch.object(recording, "exiftool", Mock(return_value=b"47.41")), pytest.raises(Unusable):
        shareable(recorded("mp4"), "video/mp4")


def test_a_recording_that_nobody_can_look_at_is_refused():
    with without("exiftool", "ffmpeg"), pytest.raises(Unusable, match="invalid_recording"):
        shareable(b"film", "video/mp4")


def test_a_recording_that_nobody_can_look_at_goes_out_on_request():
    with without("exiftool", "ffmpeg"):
        assert shareable(b"film", "video/mp4", keep_private=True) == b"film"


@needs_recorder()
def test_a_tool_that_takes_too_long_counts_as_failed():
    def slow(command, **_):
        raise subprocess.TimeoutExpired(command, 1)

    source = recorded("mp4")

    with patch.object(subprocess, "run", slow), pytest.raises(Unusable, match="invalid_recording"):
        shareable(source, "video/mp4")


@needs_recorder()
def test_an_upload_cannot_bring_in_another_file(tmp_path):
    (tmp_path / "secret.mp4").write_bytes(recorded("mp4"))

    with without("exiftool"), pytest.raises(Unusable, match="invalid_recording"):
        shareable(manifest(str(tmp_path / "secret.mp4")), "video/mp4")

