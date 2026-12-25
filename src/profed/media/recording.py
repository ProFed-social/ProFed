# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import logging
import subprocess
import tempfile
from pathlib import Path
from typing import Optional

from profed.core.media_storage.metadata import exiftool

from .containers import demuxer, muxer
from .picture import unusable


logger = logging.getLogger(__name__)


def timeout() -> float:
    return 60.0


def private() -> tuple[str, ...]:
    return ("-xmp:*gps*=", "-*SerialNumber=", "-*GPSCoordinates=", "-*LocationInformation=")


def private_names() -> tuple[str, ...]:
    return ("-*GPS*", "-*SerialNumber*", "-Location", "--XMP-iptcCore:Location")


def unlocated() -> tuple[str, ...]:
    return ("-metadata", "location=", "-metadata:s", "location=")


def undescribed() -> tuple[str, ...]:
    return ("-map_metadata", "-1")


def ffmpeg(*arguments: str) -> bool:
    def finished(result: subprocess.CompletedProcess) -> bool:
        if result.returncode != 0:
            logger.warning("ffmpeg failed: %s", result.stderr.decode(errors="replace").strip()[:200])
        return result.returncode == 0

    try:
        return finished(subprocess.run(["ffmpeg", "-nostdin", "-v", "error", *arguments],
                                       capture_output=True,
                                       timeout=timeout()))
    except FileNotFoundError:
        logger.warning("ffmpeg is not installed, recordings cannot be repacked")
        return False
    except subprocess.TimeoutExpired:
        logger.warning("ffmpeg took too long")
        return False


def shareable(data: bytes, content_type: str, *, keep_private: bool = False) -> bytes:
    def without_private(directory: Path) -> Optional[bytes]:
        source = directory / "source"

        def revealed(recording: Path) -> Optional[bytes]:
            return exiftool("-ee", "-s3", *private_names(), str(recording))

        def edited() -> Optional[bytes]:
            target = directory / "edited"
            return (target.read_bytes()
                    if (exiftool("-o", str(target), *private(), str(source)) is not None and
                        revealed(target) == b"") else
                    None)

        def repacked(target: Path, *metadata: str) -> Optional[Path]:
            return (target
                    if ffmpeg("-f",
                              demuxer(content_type),
                              "-i",
                              str(source),
                              "-map",
                              "0:v?",
                              "-map",
                              "0:a?",
                              "-c",
                              "copy",
                              *metadata,
                              "-f",
                              muxer(content_type),
                              str(target)) else
                    None)

        def described() -> Optional[bytes]:
            target = repacked(directory / "described", *unlocated())
            return target.read_bytes() if target is not None and revealed(target) == b"" else None

        def bare() -> Optional[bytes]:
            target = repacked(directory / "bare", *undescribed())
            return target.read_bytes() if target is not None and not revealed(target) else None

        source.write_bytes(data)
        return data if revealed(source) == b"" else edited() or described() or bare()

    def cleaned() -> Optional[bytes]:
        with tempfile.TemporaryDirectory(prefix="profed-recording-") as directory:
            return without_private(Path(directory))

    return data if keep_private else cleaned() or unusable("invalid_recording")

