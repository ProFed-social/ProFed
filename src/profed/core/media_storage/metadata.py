# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import io
import logging
import subprocess
import tempfile
from pathlib import Path
from typing import Optional

from PIL import Image


logger = logging.getLogger(__name__)


def timeout() -> float:
    return 20.0


def carried() -> tuple[str, ...]:
    return ("-all:all",
            "--*Thumbnail*",
            "--*Preview*",
            "--IFD1:all",
            "--MakerNotes",
            "--ExifImageWidth",
            "--ExifImageHeight")


def private() -> tuple[str, ...]:
    return ("-gps:all=", "-xmp:*gps*=", "-*SerialNumber=", "-MakerNotes:all=", "-trailer:all=", "-MPF:all=")


def private_names() -> tuple[str, ...]:
    return ("-*GPS*", "-*SerialNumber*")


def exiftool(*arguments: str) -> Optional[bytes]:
    def finished(result: subprocess.CompletedProcess) -> Optional[bytes]:
        return (result.stdout
                if result.returncode == 0 else
                logger.warning("exiftool failed: %s", result.stderr.decode(errors="replace").strip()[:200]))

    try:
        return finished(subprocess.run(["exiftool", "-config", "", "-q", *arguments],
                                       capture_output=True,
                                       timeout=timeout()))
    except FileNotFoundError:
        logger.warning("exiftool is not installed, images lose their metadata")
        return None
    except subprocess.TimeoutExpired:
        logger.warning("exiftool took too long")
        return None


def color_family(data: bytes) -> str:
    def family(mode: str) -> str:
        return {"L": "gray", "LA": "gray", "CMYK": "cmyk"}.get(mode, "rgb")

    return family(Image.open(io.BytesIO(data)).mode)


def transferred(source: bytes, target: bytes, *, upright: bool = False) -> bytes:
    def copied(directory: Path) -> bytes:
        (directory / "source").write_bytes(source)
        (directory / "target").write_bytes(target)

        return (target
                if exiftool("-overwrite_original",
                            "-tagsFromFile",
                            str(directory / "source"),
                            *carried(),
                            *(("-icc_profile",) if color_family(source) == color_family(target) else ()),
                            *(("--Orientation",) if upright else ()),
                            str(directory / "target")) is None else
                (directory / "target").read_bytes())

    with tempfile.TemporaryDirectory(prefix="profed-metadata-") as directory:
        return copied(Path(directory))


def without_private(data: bytes) -> Optional[bytes]:
    def cleaned(image: Path) -> Optional[bytes]:
        image.write_bytes(data)

        return (image.read_bytes()
                if (exiftool("-overwrite_original", *private(), str(image)) is not None and
                    exiftool("-s3", *private_names(), str(image)) == b"") else
                None)

    with tempfile.TemporaryDirectory(prefix="profed-metadata-") as directory:
        return cleaned(Path(directory) / "image")

