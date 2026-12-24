# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import subprocess
from unittest.mock import patch

import pytest
from PIL import Image

from profed.core.media_storage import metadata, variants

from _fakes.pictures import encoded, halves, needs_exiftool, opened, personal, phone_picture, tag, tagged


def formats():
    return ("JPEG", "PNG", "WEBP")


def exiftool_that(outcome):
    def run(command, **_):
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    return patch.object(subprocess, "run", run)


def failures():
    return [FileNotFoundError("exiftool"),
            subprocess.TimeoutExpired("exiftool", 1),
            subprocess.CompletedProcess("exiftool", 1, b"", b"cannot write this")]


@needs_exiftool()
@pytest.mark.parametrize("source", formats())
@pytest.mark.parametrize("target", formats())
def test_the_metadata_goes_along(source, target):
    copied = metadata.transferred(tagged(encoded(halves(), source), *personal()), encoded(halves(60, 30), target))

    assert opened(copied).size == (60, 30)
    assert (tag(copied, "Artist"), tag(copied, "Copyright"), tag(copied, "Description")) == ("Ann",
                                                                                             "CC BY Ann",
                                                                                             "A picture")
    assert tag(copied, "GPSLatitude") != ""


@needs_exiftool()
def test_the_orientation_goes_along_unless_the_pixels_are_upright():
    source = tagged(encoded(halves()), "-n", "-Orientation=6")

    assert tag(metadata.transferred(source, encoded(halves())), "Orientation") == "Rotate 90 CW"
    assert tag(metadata.transferred(source, encoded(halves()), upright=True), "Orientation") == ""


@needs_exiftool()
def test_an_embedded_thumbnail_stays_behind(tmp_path):
    (tmp_path / "thumbnail.jpg").write_bytes(encoded(halves(60, 30)))
    source = tagged(encoded(halves()), f"-ThumbnailImage<={tmp_path / 'thumbnail.jpg'}", "-Artist=Ann")

    copied = metadata.transferred(source, encoded(halves()))

    assert tag(source, "ThumbnailImage") != ""
    assert (tag(copied, "ThumbnailImage"), tag(copied, "Artist")) == ("", "Ann")


@needs_exiftool()
@pytest.mark.parametrize("mode, kept", [("RGB", True), ("CMYK", False), ("L", False)])
def test_a_color_profile_goes_only_to_the_same_kind_of_colors(mode, kept):
    from PIL import ImageCms

    profile = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
    copied = metadata.transferred(encoded(Image.new(mode, (60, 30)), icc_profile=profile), encoded(halves()))

    assert ("icc_profile" in opened(copied).info) is kept


@needs_exiftool()
@pytest.mark.parametrize("image_format", formats())
def test_the_private_part_is_taken_out(image_format):
    source = tagged(encoded(halves(), image_format), *personal())
    cleaned = metadata.without_private(source)

    assert cleaned is not None
    assert (tag(cleaned, "GPS*"), tag(cleaned, "*SerialNumber*")) == ("", "")
    assert (tag(cleaned, "Artist"), tag(cleaned, "Copyright"), tag(cleaned, "City")) == ("Ann", "CC BY Ann", "Bern")
    assert opened(cleaned).tobytes() == opened(source).tobytes()


@needs_exiftool()
@pytest.mark.parametrize("image_format", formats())
def test_a_picture_without_metadata_stays_as_it_is(image_format):
    assert metadata.without_private(encoded(halves(), image_format)) == encoded(halves(), image_format)


@needs_exiftool()
def test_the_second_picture_of_a_phone_goes_and_the_first_one_stays_as_it_is():
    source = phone_picture(*personal())
    cleaned = metadata.without_private(source)

    assert cleaned is not None
    assert (opened(source).format, opened(cleaned).format) == ("MPO", "JPEG")
    assert opened(cleaned).tobytes() == opened(source).tobytes()
    assert tag(cleaned, "Copyright") == "CC BY Ann"


@needs_exiftool()
def test_a_video_behind_the_picture_goes():
    cleaned = metadata.without_private(encoded(halves()) + b"\x00\x00\x00\x18ftypmp42 filmed in Bern")

    assert cleaned == encoded(halves())


@pytest.mark.parametrize("failure", failures())
def test_without_exiftool_the_target_stays_and_nothing_counts_as_cleaned(failure, caplog):
    with exiftool_that(failure):
        assert metadata.transferred(encoded(halves()), encoded(halves(60, 30))) == encoded(halves(60, 30))
        assert metadata.without_private(encoded(halves())) is None

    assert "exiftool" in caplog.text


def test_metadata_that_is_still_there_afterwards_counts_as_failure():
    with exiftool_that(subprocess.CompletedProcess("exiftool", 0, b"47 deg", b"")):
        assert metadata.without_private(encoded(halves())) is None


@needs_exiftool()
@pytest.mark.asyncio
async def test_scaled_and_boxed_pictures_carry_the_metadata(fake_bus, fake_media_storage):
    stored = await fake_media_storage.store(tagged(encoded(halves()), *personal()), "image/jpeg")

    await variants.scale_image(stored.file_id, "large", width=60)
    await variants.box_image(stored.file_id, "boxed", edge=50)

    assert [tag(await fake_media_storage.retrieve(f"{stored.file_id}_{variant}"), "Copyright")
            for variant in ("large", "boxed")] == ["CC BY Ann", "CC BY Ann"]

