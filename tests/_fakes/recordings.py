# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import functools
import shutil
import subprocess
import tempfile
from pathlib import Path

import pytest


def needs_ffmpeg():
    return pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg is not installed")


def needs_recorder():
    return pytest.mark.skipif(shutil.which("exiftool") is None or shutil.which("ffmpeg") is None,
                              reason="exiftool or ffmpeg is not installed")


def needs_encoder(name: str):
    def encoders() -> list[str]:
        return ([]
                if shutil.which("ffmpeg") is None else
                subprocess.run(["ffmpeg", "-v", "error", "-encoders"], capture_output=True).stdout.decode().split())

    return pytest.mark.skipif(name not in encoders(), reason=f"ffmpeg cannot write {name}")


def content_types() -> dict[str, str]:
    return {"mp4": "video/mp4",
            "mov": "video/quicktime",
            "webm": "video/webm",
            "ogv": "video/ogg",
            "m4a": "audio/mp4",
            "mp3": "audio/mpeg",
            "ogg": "audio/ogg",
            "flac": "audio/flac",
            "wav": "audio/wav"}


def codecs(suffix: str) -> tuple[str, ...]:
    return {"mp4": ("-c:v", "mpeg4", "-c:a", "aac"),
            "mov": ("-c:v", "mpeg4", "-c:a", "aac"),
            "webm": ("-c:v", "libvpx", "-c:a", "libopus"),
            "ogv": ("-c:v", "libtheora", "-c:a", "libvorbis")}.get(suffix, ("-vn",))


def located() -> tuple[str, ...]:
    return ("-metadata", "location=+47.4100+008.5400/")


@functools.cache
def recorded(suffix: str, *options: str) -> bytes:
    with tempfile.TemporaryDirectory() as directory:
        target = Path(directory) / f"recording.{suffix}"
        subprocess.run(["ffmpeg",
                        "-v",
                        "error",
                        "-f",
                        "lavfi",
                        "-i",
                        "testsrc=duration=0.4:size=64x48:rate=10",
                        "-f",
                        "lavfi",
                        "-i",
                        "sine=duration=0.4",
                        *codecs(suffix),
                        "-metadata",
                        "title=Lake",
                        "-metadata",
                        "copyright=CC BY Ann",
                        *options,
                        str(target)],
                       check=True,
                       capture_output=True)
        return target.read_bytes()


def flown() -> bytes:
    with tempfile.TemporaryDirectory() as directory:
        track, film, target = (Path(directory) / name for name in ("track.srt", "film.mov", "flight.mov"))
        film.write_bytes(recorded("mov", *located()))
        track.write_text("1\n00:00:00,000 --> 00:00:00,300\nF/2.8, SS 206.14, ISO 150, EV 0, "
                         "GPS (8.5400, 47.4100, 18), D 24.26m, H 6.00m, H.S 2.10m/s, V.S 0.10m/s\n")
        subprocess.run(["ffmpeg",
                        "-v",
                        "error",
                        "-i",
                        str(film),
                        "-i",
                        str(track),
                        "-map",
                        "0",
                        "-map",
                        "1",
                        "-c",
                        "copy",
                        "-c:s",
                        "mov_text",
                        "-tag:s",
                        "text",
                        str(target)],
                       check=True,
                       capture_output=True)
        return target.read_bytes()


def seen_and_heard(data: bytes) -> list[str]:
    def hashes(output: str) -> list[str]:
        return [line for line in output.splitlines() if not line.startswith("#")]

    with tempfile.TemporaryDirectory() as directory:
        recording = Path(directory) / "recording"
        recording.write_bytes(data)
        return hashes(subprocess.run(["ffmpeg",
                                      "-v",
                                      "error",
                                      "-i",
                                      str(recording),
                                      "-map",
                                      "0:v?",
                                      "-map",
                                      "0:a?",
                                      "-c",
                                      "copy",
                                      "-f",
                                      "streamhash",
                                      "-"],
                                     check=True,
                                     capture_output=True).stdout.decode())


def found(data: bytes, *names: str) -> str:
    return subprocess.run(["exiftool", "-q", "-ee", "-s3", *(f"-{name}" for name in names), "-"],
                          input=data,
                          capture_output=True).stdout.decode().strip()


def position(data: bytes) -> str:
    return found(data, "*GPS*", "*LocationInformation*", "Location", "*SerialNumber*")


def manifest(target: str) -> bytes:
    return f"""<?xml version="1.0"?>
               <MPD xmlns="urn:mpeg:dash:schema:mpd:2011"
                    type="static"
                    mediaPresentationDuration="PT1S"
                    profiles="urn:mpeg:dash:profile:isoff-on-demand:2011">
                 <Period>
                   <AdaptationSet mimeType="video/mp4">
                     <Representation id="1" bandwidth="1000" codecs="mp4v">
                       <BaseURL>{target}</BaseURL>
                       <SegmentBase indexRange="0-1"/>
                     </Representation>
                   </AdaptationSet>
                 </Period>
               </MPD>""".lstrip().encode()

