# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import io
from typing import NamedTuple, NoReturn, Optional

from PIL import Image, ImageOps, ImageSequence

from profed.core.media_storage.metadata import transferred, without_private
from profed.core.media_storage.variants import baseline_jpeg


class Picture(NamedTuple):
    data: bytes
    content_type: str
    width: int
    height: int


class Crop(NamedTuple):
    left: int
    top: int
    width: int
    seen: Optional[tuple[int, int]] = None


class Unusable(ValueError):
    pass


def content_types() -> dict[str, str]:
    return {"JPEG": "image/jpeg", "PNG": "image/png", "WEBP": "image/webp"}


def attached_types() -> dict[str, str]:
    return {**content_types(), "GIF": "image/gif", "MPO": "image/jpeg"}


def drawn_formats() -> dict[str, str]:
    return {"MPO": "JPEG", "GIF": "PNG"}


def readable_formats() -> tuple[str, ...]:
    return ("JPEG", "PNG", "WEBP", "GIF")


def unusable(detail: str) -> NoReturn:
    raise Unusable(detail)


def decoded(data: bytes) -> tuple[Image.Image, bool]:
    def opened(encoded: bytes) -> Image.Image:
        image = Image.open(io.BytesIO(encoded), formats=readable_formats())
        image.load()
        return image

    def transcoded() -> Image.Image:
        try:
            return opened(baseline_jpeg(data))
        except (OSError, SyntaxError, ValueError):
            unusable("invalid_image")

    try:
        return opened(data), not getattr(Image.open(io.BytesIO(data)), "is_animated", False)
    except Image.UnidentifiedImageError:
        unusable("unsupported_media_type")
    except Image.DecompressionBombError:
        unusable("invalid_image")
    except (OSError, SyntaxError, ValueError):
        return transcoded(), False


def region(size: tuple[int, int], ratio: int, crop: Optional[Crop], *, centered: bool) -> tuple[int, int, int, int]:
    def middle(width: int, height: int) -> tuple[int, int, int, int]:
        return ((size[0] - width) // 2,
                (size[1] - height) // 2,
                (size[0] - width) // 2 + width,
                (size[1] - height) // 2 + height)

    def fitting(width: int) -> tuple[int, int, int, int]:
        return middle(width, max(1, width // ratio))

    def chosen(left: int, top: int, width: int) -> tuple[int, int, int, int]:
        height = max(1, round(width / ratio))
        return ((left, top, left + width, min(top + height, size[1]))
                if left >= 0 and top >= 0 and width > 0 and left + width <= size[0] and top + height <= size[1] + 1 else
                unusable("invalid_crop"))

    return (chosen(crop.left, crop.top, crop.width)
            if crop is not None else
            fitting(min(size[0], size[1] * ratio))
            if centered else
            (0, 0, *size))


def drawn(image: Image.Image, box: tuple[int, int, int, int], drawn_format: str) -> bytes:
    def colored(part: Image.Image) -> Image.Image:
        return (part.convert("RGB")
                if drawn_format == "JPEG" and part.mode not in ("RGB", "L") else
                part.convert("RGBA")
                if part.mode in ("P", "PA") or "transparency" in part.info else
                part)

    def bare(part: Image.Image) -> Image.Image:
        part.info = {}
        return part

    def saved(part: Image.Image) -> bytes:
        buffer = io.BytesIO()
        part.save(buffer,
                  format=drawn_format,
                  **({"quality": 95} if drawn_format != "PNG" else {}),
                  **({"subsampling": 0} if drawn_format == "JPEG" else {}))
        return buffer.getvalue()

    return saved(bare(colored(image.crop(box))))


def drawn_moving(data: bytes, image_format: str) -> bytes:
    def opened() -> Image.Image:
        return Image.open(io.BytesIO(data))

    def shown_for(frame: Image.Image) -> float:
        frame.load()
        return frame.info.get("duration", 0)

    def pace() -> dict:
        return {"duration": [shown_for(frame) for frame in ImageSequence.Iterator(opened())],
                **{key: value for key, value in opened().info.items() if key == "loop"}}

    def saved(buffer: io.BytesIO) -> bytes:
        opened().save(buffer, format=image_format, save_all=True, quality=95, comment=b"", **pace())
        return buffer.getvalue()

    return saved(io.BytesIO())


def attachment(data: bytes, *, keep_private: bool = False) -> Picture:
    def finished(image: Image.Image, upright: Image.Image, image_format: str) -> Picture:
        def moving() -> bool:
            return image_format == "GIF" or (image_format != "MPO" and getattr(image, "is_animated", False))

        def redrawn() -> bytes:
            return (drawn_moving(data, image_format)
                    if moving() else
                    drawn(upright, (0, 0, *upright.size), drawn_formats().get(image_format, image_format)))

        return Picture(data if keep_private else without_private(data) or redrawn(),
                       attached_types()[image_format],
                       *upright.size)

    def seen(image: Image.Image) -> Picture:
        return finished(image, ImageOps.exif_transpose(image), image.format or "")

    return seen(decoded(data)[0])


def prepared(data: bytes,
             *,
             ratio: int,
             centered: bool = False,
             crop: Optional[Crop] = None,
             keep_private: bool = False) -> Picture:
    def finished(image: Image.Image, still: bool, source_format: str) -> Picture:
        def within(box: tuple[int, int, int, int]) -> Picture:
            def redrawn() -> bytes:
                return drawn(image, box, drawn_formats().get(source_format, source_format))

            def described(pixels: bytes) -> bytes:
                def permitted(described_pixels: bytes) -> bytes:
                    return described_pixels if keep_private else without_private(described_pixels) or pixels

                return permitted(transferred(data, pixels, upright=True))

            def untouched() -> bytes:
                return data if keep_private else without_private(data) or redrawn()

            return Picture(untouched()
                           if still and source_format in content_types() and box == (0, 0, *image.size) else
                           described(redrawn()),
                           content_types()[drawn_formats().get(source_format, source_format)],
                           box[2] - box[0],
                           box[3] - box[1])

        return within(region(image.size, ratio, crop, centered=centered))

    def oriented(image: Image.Image, still: bool) -> Picture:
        def as_seen(upright: Image.Image) -> Picture:
            return (finished(upright, still, image.format or "")
                    if crop is None or crop.seen in (None, upright.size) else
                    finished(image, False, image.format or "")
                    if crop.seen == image.size else
                    unusable("invalid_crop"))

        return as_seen(ImageOps.exif_transpose(image))

    return oriented(*decoded(data))

