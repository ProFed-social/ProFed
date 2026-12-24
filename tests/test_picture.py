# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import subprocess
from unittest.mock import patch

import pytest
from PIL import Image, ImageSequence

from profed.media import picture
from profed.media.picture import Crop, Unusable, attachment, prepared

from _fakes.pictures import (encoded,
                             frames,
                             halves,
                             looks,
                             needs_exiftool,
                             opened,
                             personal,
                             phone_picture,
                             pixel,
                             tag,
                             tagged)


def animated(image_format):
    return encoded(halves(), image_format, save_all=True, append_images=[Image.new("RGB", (600, 300), "green")])


def without_programs():
    def run(command, **_):
        raise FileNotFoundError(command[0])

    return patch.object(subprocess, "run", run)


def test_the_chosen_square_is_what_remains():
    result = prepared(encoded(halves()), ratio=1, crop=Crop(300, 10, 200))

    assert (result.width, result.height, result.content_type) == (200, 200, "image/jpeg")
    assert opened(result.data).size == (200, 200)
    assert looks(result.data, (5, 5)) == "blue"


def test_a_banner_is_a_third_as_high_as_wide():
    result = prepared(encoded(halves()), ratio=3, crop=Crop(0, 100, 300))

    assert opened(result.data).size == (300, 100)
    assert looks(result.data, (290, 90)) == "red"


@pytest.mark.parametrize("size, square", [((600, 300), 300), ((300, 600), 300), ((400, 400), 400)])
def test_without_a_choice_an_avatar_is_the_middle(size, square):
    result = prepared(encoded(halves(*size)), ratio=1, centered=True)

    assert opened(result.data).size == (square, square)
    assert (looks(result.data, (5, 5)), looks(result.data, (square - 5, 5))) == ("red", "blue")


def test_a_choice_wins_over_the_middle():
    assert looks(prepared(encoded(halves()), ratio=1, centered=True, crop=Crop(300, 0, 300)).data, (5, 5)) == "blue"


def test_without_a_choice_a_banner_stays_whole():
    assert opened(prepared(encoded(halves()), ratio=3).data).size == (600, 300)


@pytest.mark.parametrize("crop", [Crop(301, 0, 300),
                                  Crop(0, 2, 300),
                                  Crop(0, 0, 0),
                                  Crop(-1, 0, 100),
                                  Crop(0, -1, 100),
                                  Crop(0, 0, 601)])
def test_a_choice_outside_the_picture_is_refused(crop):
    with pytest.raises(Unusable, match="invalid_crop"):
        prepared(encoded(halves()), ratio=1, crop=crop)


@needs_exiftool()
@pytest.mark.parametrize("crop, color", [(Crop(0, 300, 300, (300, 600)), "blue"),
                                         (Crop(300, 0, 300, (600, 300)), "blue"),
                                         (Crop(0, 0, 300, (600, 300)), "red")])
def test_the_part_is_taken_from_the_picture_as_it_was_seen(crop, color):
    result = prepared(tagged(encoded(halves()), "-n", "-Orientation=6"), ratio=1, crop=crop)

    assert opened(result.data).size == (300, 300)
    assert {looks(result.data, (5, 5)), looks(result.data, (294, 294))} == {color}
    assert tag(result.data, "Orientation") == ""


@needs_exiftool()
def test_a_whole_picture_that_was_seen_unturned_loses_its_orientation():
    turned = tagged(encoded(halves(600, 200), "WEBP"), "-n", "-Orientation=6", "-Artist=Ann")
    result = prepared(turned, ratio=3, crop=Crop(0, 0, 600, (600, 200)), keep_private=True)

    assert (opened(result.data).size, tag(result.data, "Orientation"), tag(result.data, "Artist")) == ((600, 200),
                                                                                                       "",
                                                                                                       "Ann")


def test_a_part_of_another_picture_is_refused():
    with pytest.raises(Unusable, match="invalid_crop"):
        prepared(encoded(halves()), ratio=1, crop=Crop(0, 0, 100, (600, 301)))


def test_a_banner_may_miss_the_edge_by_rounding():
    assert opened(prepared(encoded(halves(500, 166)), ratio=3, crop=Crop(0, 0, 500)).data).size == (500, 166)


@pytest.mark.parametrize("image_format", (None, "TIFF", "BMP"))
def test_other_files_are_refused(image_format):
    with pytest.raises(Unusable, match="unsupported_media_type"):
        prepared(encoded(halves(), image_format) if image_format is not None else b"text", ratio=1)


@pytest.mark.parametrize("image_format", ("JPEG", "PNG"))
def test_a_broken_picture_is_refused(image_format):
    noise = Image.effect_noise((400, 400), 90).convert("RGB")

    with pytest.raises(Unusable, match="invalid_image"):
        prepared(encoded(noise, image_format)[:3000], ratio=1)


def test_a_picture_that_would_fill_the_memory_is_refused(monkeypatch):
    monkeypatch.setattr(Image, "MAX_IMAGE_PIXELS", 1000)

    with pytest.raises(Unusable, match="invalid_image"):
        prepared(encoded(halves()), ratio=1)


@pytest.mark.parametrize("source, target", [("JPEG", "image/jpeg"),
                                            ("PNG", "image/png"),
                                            ("WEBP", "image/webp"),
                                            ("GIF", "image/png"),
                                            ("MPO", "image/jpeg")])
def test_the_format_stays_where_it_can(source, target):
    result = prepared(encoded(halves(), source), ratio=1, centered=True)

    assert (result.content_type, Image.MIME[opened(result.data).format or ""]) == (target, target)


@pytest.mark.parametrize("image_format", ("GIF", "WEBP", "PNG", "MPO"))
def test_moving_and_double_pictures_become_their_first(image_format):
    result = prepared(animated(image_format), ratio=3, keep_private=True)

    assert getattr(opened(result.data), "is_animated", False) is False
    assert looks(result.data, (10, 10)) == "red"


def test_transparency_survives():
    clear = Image.new("RGBA", (60, 30), (255, 0, 0, 0))

    assert pixel(prepared(encoded(clear, "PNG"), ratio=1, centered=True).data, (5, 5), "RGBA")[3] == 0


def test_a_color_that_stands_for_transparent_survives():
    clear = encoded(Image.new("RGB", (60, 30), "red"), "PNG", transparency=(255, 0, 0))

    assert pixel(prepared(clear, ratio=1, centered=True).data, (5, 5), "RGBA")[3] == 0


def test_a_whole_picture_with_everything_kept_stays_untouched():
    assert prepared(encoded(halves()), ratio=3, keep_private=True).data == encoded(halves())


@needs_exiftool()
def test_a_whole_picture_keeps_its_pixels():
    source = tagged(encoded(halves()), *personal())
    result = prepared(source, ratio=3)

    assert opened(result.data).tobytes() == opened(source).tobytes()
    assert (tag(result.data, "GPS*"), tag(result.data, "*SerialNumber*"), tag(result.data, "Artist")) == ("", "", "Ann")


@needs_exiftool()
@pytest.mark.parametrize("keep, serial", [(True, True), (False, False)])
def test_a_cropped_picture_keeps_what_was_asked_for(keep, serial):
    result = prepared(tagged(encoded(halves()), *personal()), ratio=1, centered=True, keep_private=keep)

    assert (tag(result.data, "Copyright"), tag(result.data, "City")) == ("CC BY Ann", "Bern")
    assert (tag(result.data, "GPSLatitude") != "", tag(result.data, "LensSerialNumber") != "") == (serial, serial)


@needs_exiftool()
def test_a_turned_picture_is_chosen_and_stored_upright():
    result = prepared(tagged(encoded(halves()), "-n", "-Orientation=6"), ratio=1, crop=Crop(0, 300, 300))

    assert opened(result.data).size == (300, 300)
    assert (looks(result.data, (5, 5)), tag(result.data, "Orientation")) == ("blue", "")


@needs_exiftool()
def test_private_data_never_stays_when_it_cannot_be_removed():
    source = tagged(encoded(halves()), *personal())

    with patch.object(picture, "without_private", lambda _: None):
        whole, cropped = prepared(source, ratio=3), prepared(source, ratio=1, centered=True)

    assert [tag(result.data, "GPS*") for result in (whole, cropped)] == ["", ""]
    assert (opened(whole.data).size, opened(cropped.data).size) == ((600, 300), (300, 300))


@needs_exiftool()
def test_without_the_programs_a_picture_loses_all_metadata():
    source = tagged(encoded(halves()), *personal())

    with without_programs():
        results = [prepared(source, ratio=3), prepared(source, ratio=1, centered=True)]

    assert [(tag(result.data, "GPS*"), tag(result.data, "Artist")) for result in results] == [("", ""), ("", "")]


def test_a_jpeg_only_jpegtran_can_read_is_drawn_anew(monkeypatch):
    broken = encoded(Image.effect_noise((400, 400), 90).convert("RGB"))[:3000]
    monkeypatch.setattr(picture, "baseline_jpeg", lambda _: encoded(halves()))

    result = prepared(broken, ratio=3, keep_private=True)

    assert opened(result.data).size == (600, 300)
    assert looks(result.data, (5, 5)) == "red"


def attached_formats():
    return [("JPEG", "image/jpeg"), ("PNG", "image/png"), ("WEBP", "image/webp"), ("GIF", "image/gif")]


@needs_exiftool()
@pytest.mark.parametrize("image_format, content_type", attached_formats())
@pytest.mark.parametrize("keep_private", [False, True])
def test_an_attached_picture_loses_nothing_but_what_is_private(image_format, content_type, keep_private):
    source = tagged(encoded(halves(), image_format), "-XMP-dc:Rights=CC BY Ann", "-XMP-exif:GPSLatitude=47.4")

    result = attachment(source, keep_private=keep_private)

    assert (result.width, result.height, result.content_type) == (600, 300, content_type)
    assert opened(result.data).tobytes() == opened(source).tobytes()
    assert tag(result.data, "Rights") == "CC BY Ann"
    assert (tag(result.data, "GPSLatitude") != "") is keep_private


@needs_exiftool()
def test_a_picture_whose_private_part_is_wanted_is_not_touched():
    source = phone_picture(*personal())

    assert attachment(source, keep_private=True).data == source


@needs_exiftool()
@pytest.mark.parametrize("image_format", ["GIF", "WEBP", "PNG"])
def test_an_attached_picture_keeps_moving(image_format):
    source = tagged(animated(image_format), "-XMP-exif:GPSLatitude=47.4")

    result = attachment(source)

    assert frames(result.data) == frames(source)
    assert tag(result.data, "GPSLatitude") == ""


@needs_exiftool()
def test_the_size_of_a_turned_picture_is_the_one_people_see():
    source = tagged(encoded(halves()), "-n", "-Orientation=6")

    result = attachment(source)

    assert ((result.width, result.height), result.data) == ((300, 600), source)


@needs_exiftool()
@pytest.mark.parametrize("source, content_type", [(lambda: tagged(encoded(halves()), *personal()), "image/jpeg"),
                                                  (lambda: phone_picture(*personal()), "image/jpeg"),
                                                  (lambda: tagged(encoded(halves(), "PNG"), *personal()), "image/png"),
                                                  (lambda: tagged(encoded(halves(), "WEBP"), *personal()),
                                                   "image/webp"),
                                                  (lambda: tagged(encoded(halves(), "GIF"), *personal()), "image/gif")])
def test_an_attached_picture_that_cannot_be_cleaned_is_drawn_anew(source, content_type):
    with patch.object(picture, "without_private", lambda _: None):
        result = attachment(source())

    assert (opened(result.data).size, result.content_type) == ((600, 300), content_type)
    assert Image.MIME[opened(result.data).format or ""] == content_type
    assert (looks(result.data, (5, 5)), looks(result.data, (594, 5))) == ("red", "blue")
    assert (tag(result.data, "GPS*"), tag(result.data, "Artist")) == ("", "")


@needs_exiftool()
@pytest.mark.parametrize("image_format", ["GIF", "WEBP", "PNG"])
def test_a_moving_picture_that_cannot_be_cleaned_is_drawn_anew_and_keeps_moving(image_format):
    source = tagged(encoded(halves(),
                            image_format,
                            save_all=True,
                            append_images=[Image.new("RGB", (600, 300), "green"), halves(600, 300, "blue", "red")],
                            duration=[100, 250, 400],
                            loop=3),
                    *personal())

    with patch.object(picture, "without_private", lambda _: None):
        result = attachment(source)

    assert opened(result.data).format == image_format
    assert [duration for _, duration in frames(result.data)] == [100, 250, 400]
    assert opened(result.data).info.get("loop") == 3
    assert [looks(encoded(frame.convert("RGB"), "PNG"), (5, 5))
            for frame in ImageSequence.Iterator(opened(result.data))][::2] == ["red", "blue"]
    assert [tag(source, name) != "" for name in ("GPS*", "Description", "Artist")] == [True, True, True]
    assert [tag(result.data, name) for name in ("GPS*", "Description", "Artist")] == ["", "", ""]


@pytest.mark.parametrize("data, reason", [(b"no picture at all", "unsupported_media_type"),
                                          (encoded(halves(), "PNG")[:-200], "invalid_image")])
def test_what_is_no_picture_cannot_be_attached(data, reason):
    with pytest.raises(Unusable, match=reason):
        attachment(data)


def test_a_comment_in_a_moving_picture_goes_when_it_is_drawn_anew():
    source = encoded(halves(), "GIF", save_all=True, append_images=[halves(300, 600)], comment=b"in Bern")

    with patch.object(picture, "without_private", lambda _: None):
        assert b"Bern" not in attachment(source).data

