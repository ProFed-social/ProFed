# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from collections.abc import Callable
from typing import Annotated, NoReturn, Optional

from fastapi import APIRouter, Depends, HTTPException
from starlette.datastructures import UploadFile

from profed.components.api.c2s.friendica.photos.albums import Album, album_named, album_of, albums, unused_pictures
from profed.components.api.c2s.friendica.photos.photo import date_of, listed, single
from profed.components.api.c2s.shared.auth import claimed_username, current_user, recorded_person
from profed.components.api.c2s.shared.media import storage
from profed.components.api.c2s.shared.media.files import described, owned_file, owner_of, publish_deleted
from profed.components.api.c2s.shared.media.upload import process_upload
from profed.components.api.c2s.shared.submitted import submitted
from profed.components.api.http import not_found_if_none
from profed.models import MediaKind


router = APIRouter()


async def init(config: dict) -> None:
    return None


def answers(path: str, *methods: str) -> Callable:
    def registered(endpoint: Callable) -> Callable:
        for method in methods:
            router.add_api_route(path, endpoint, methods=[method])
            router.add_api_route(f"{path}.json", endpoint, methods=[method], include_in_schema=False)

        return endpoint

    return registered


def refused(message: str) -> NoReturn:
    raise HTTPException(status_code=400, detail=message)


def is_picture(content_type: Optional[str]) -> bool:
    return MediaKind.of(content_type or "") is MediaKind.image


async def picture_of(photo_id: str, claims: dict) -> Optional[dict]:
    file = await owned_file(photo_id, claims)

    return file if file is not None and is_picture(file["content_type"]) else None


async def picture_named(fields: dict, claims: dict) -> dict:
    return (await picture_of(str(fields.get("photo_id") or refused("no photo_id specified")), claims) or
            refused("photo not available"))


@answers("/photoalbums", "GET")
async def photoalbums(claims: Annotated[dict, Depends(current_user)]):
    groups = {(group["in_profile"], group["unused"]): group
              for group in await (await storage.storage()).picture_groups(await owner_of(claims))}

    return [{"name": album.name,
             "created": date_of(groups[album.in_profile, album.unused]["since"]),
             "count": groups[album.in_profile, album.unused]["files"]}
            for album in albums()
            if (album.in_profile, album.unused) in groups]


@answers("/photoalbum", "GET")
async def photoalbum(claims: Annotated[dict, Depends(current_user)],
                     *,
                     album: str = "",
                     offset: int = 0,
                     limit: int = 50,
                     latest_first: bool = False):
    chosen = album_named(album or refused("no album name specified"))

    return [listed(picture)
            for picture in await (await storage.storage()).pictures(await owner_of(claims),
                                                                    in_profile=chosen.in_profile,
                                                                    unused=chosen.unused,
                                                                    newest_first=latest_first,
                                                                    limit=min(max(limit, 1), 500),
                                                                    offset=max(offset, 0))] if chosen else []


@answers("/photoalbum/update", "POST")
async def rename_album(claims: Annotated[dict, Depends(current_user)]):
    refused("albums follow from where a picture is used and cannot be renamed")


@answers("/photoalbum/delete", "POST", "DELETE")
async def delete_album(claims: Annotated[dict, Depends(current_user)], fields: Annotated[dict, Depends(submitted)]):
    async def contained(chosen: Optional[Album]) -> list[str]:
        if chosen not in (None, unused_pictures()):
            refused(f"only the album `{unused_pictures().name}` can be deleted")

        return [picture["file_id"]
                for picture in await (await storage.storage()).pictures(await owner_of(claims),
                                                                        in_profile=False,
                                                                        unused=True)] if chosen else []

    album = str(fields.get("album") or refused("no albumname specified"))
    await publish_deleted(await contained(album_named(album)) or refused("album not available"), claims)

    return {"result": "deleted", "message": f"album `{album}` with all containing photos has been deleted."}


@answers("/photos/list", "GET")
async def photos(claims: Annotated[dict, Depends(current_user)]):
    return [listed(picture) for picture in await (await storage.storage()).pictures(await owner_of(claims))]


@answers("/photo", "GET")
async def photo(claims: Annotated[dict, Depends(current_user)], photo_id: str = ""):
    return single(not_found_if_none(await picture_of(photo_id or refused("no photo_id specified"), claims),
                                    "photo not available"))


@answers("/photo/create", "POST")
async def create_photo(claims: Annotated[dict, Depends(current_user)], fields: Annotated[dict, Depends(submitted)]):
    def picture(media) -> UploadFile:
        return (refused("no media data submitted")
                if not isinstance(media, UploadFile) else
                media
                if is_picture(media.content_type) else
                refused("only pictures belong into an album"))

    owner = await owner_of(claims)
    uploaded = await process_upload(claimed_username(claims),
                                    picture(fields.get("media")),
                                    str(fields.get("desc") or ""),
                                    **recorded_person(claims))

    return single(not_found_if_none(await (await storage.storage()).file(owner, uploaded.id), "photo not available"))


@answers("/photo/update", "POST")
async def update_photo(claims: Annotated[dict, Depends(current_user)], fields: Annotated[dict, Depends(submitted)]):
    picture = await picture_named(fields, claims)

    if fields.get("album_new") not in (None, "", fields.get("album"), album_of(picture).name):
        refused("albums follow from where a picture is used, it cannot be moved")
    if fields.get("media"):
        refused("a picture cannot be replaced")
    if fields.get("desc") is None:
        return {"result": "cancelled", "message": f"Nothing to update for image id `{picture['file_id']}`."}

    await described(picture, str(fields["desc"]), claims)

    return {"result": "updated", "message": f"Image id `{picture['file_id']}` has been updated."}


@answers("/photo/delete", "POST", "DELETE")
async def delete_photo(claims: Annotated[dict, Depends(current_user)], fields: Annotated[dict, Depends(submitted)]):
    picture = await picture_named(fields, claims)
    if not picture["free"]:
        refused("photo is still shown in a post or profile")

    await publish_deleted([picture["file_id"]], claims)

    return {"result": "deleted", "message": f"photo with id `{picture['file_id']}` has been deleted from server."}

