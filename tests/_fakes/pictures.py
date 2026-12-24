# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import io
import shutil
import subprocess
import tempfile
from pathlib import Path

import pytest
from PIL import Image, ImageSequence


def needs_exiftool():
    return pytest.mark.skipif(shutil.which("exiftool") is None, reason="exiftool is not installed")


def encoded(image: Image.Image, image_format: str = "JPEG", **options) -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, format=image_format, **options)
    return buffer.getvalue()


def opened(data: bytes) -> Image.Image:
    return Image.open(io.BytesIO(data))


def halves(width: int = 600, height: int = 300, left: str = "red", right: str = "blue") -> Image.Image:
    image = Image.new("RGB", (width, height), left)
    image.paste(Image.new("RGB", (width - width // 2, height), right), (width // 2, 0))
    return image


def pixel(data: bytes, at: tuple[int, int], mode: str) -> bytes:
    return opened(data).convert(mode).crop((*at, at[0] + 1, at[1] + 1)).tobytes()


def looks(data: bytes, at: tuple[int, int]) -> str:
    def named(red: int, green: int, blue: int) -> str:
        return "red" if red > 200 and blue < 60 else "blue" if blue > 200 and red < 60 else f"{red},{green},{blue}"

    return named(*pixel(data, at, "RGB"))


def tagged(data: bytes, *arguments: str) -> bytes:
    with tempfile.TemporaryDirectory() as directory:
        image = Path(directory) / "image"
        image.write_bytes(data)
        subprocess.run(["exiftool", "-q", "-overwrite_original", *arguments, str(image)], check=True)
        return image.read_bytes()


def tag(data: bytes, name: str) -> str:
    return subprocess.run(["exiftool", "-s3", f"-{name}", "-"], input=data, capture_output=True).stdout.decode().strip()


def personal() -> tuple[str, ...]:
    return ("-Artist=Ann",
            "-Copyright=CC BY Ann",
            "-XMP-dc:Description=A picture",
            "-IPTC:City=Bern",
            "-XMP-photoshop:City=Bern",
            "-GPSLatitude=47.4",
            "-GPSLatitudeRef=N",
            "-XMP-exif:GPSLongitude=8.5",
            "-ExifIFD:SerialNumber=4711",
            "-XMP-aux:SerialNumber=4711",
            "-LensSerialNumber=0815")


def phone_picture(*arguments: str) -> bytes:
    return tagged(encoded(halves(), "MPO", save_all=True, append_images=[Image.new("RGB", (300, 150), "green")]),
                  *arguments)


def frames(data: bytes) -> list[tuple[bytes, int | None]]:
    return [(frame.convert("RGBA").tobytes(), frame.info.get("duration"))
            for frame in ImageSequence.Iterator(opened(data))]

