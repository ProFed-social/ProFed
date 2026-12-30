# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from typing import NamedTuple, Optional


class Album(NamedTuple):
    name: str
    in_profile: bool
    unused: bool


def unused_pictures() -> Album:
    return Album("Unused", in_profile=False, unused=True)


def albums() -> list[Album]:
    return [Album("Wall Photos", in_profile=False, unused=False),
            Album("Profile Photos", in_profile=True, unused=False),
            unused_pictures()]


def album_named(name: str) -> Optional[Album]:
    return next((album for album in albums() if album.name == name), None)


def album_of(picture: dict) -> Album:
    return next(album
                for album in albums()
                if (album.in_profile, album.unused) == (picture["in_profile"], picture["unused"]))

