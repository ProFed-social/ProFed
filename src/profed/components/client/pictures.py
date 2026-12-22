# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import time
from typing import Optional

from starlette.datastructures import FormData, UploadFile

from .templating import is_picture


def kinds() -> tuple[str, ...]:
    return ("avatar", "header")


def patience() -> int:
    return 600


async def received(request) -> FormData:
    return await request.form(max_fields=10_000)


async def size_limit(client) -> Optional[int]:
    def stated(response) -> Optional[int]:
        return (response.json()["configuration"]["media_attachments"]["image_size_limit"]
                if response.status_code == 200 else
                None)

    return stated(await client.get("/api/v2/instance"))


def changed(form) -> dict[str, bool]:
    def uploaded(kind: str) -> bool:
        return isinstance(form.get(kind), UploadFile) and bool(form[kind].size)

    def removed(kind: str) -> bool:
        return form.get(f"profed_remove_{kind}") == "true"

    return {kind: uploaded(kind) for kind in kinds() if uploaded(kind) or removed(kind)}


async def with_pictures(form, data: dict[str, str]) -> dict:
    def names(kind: str) -> tuple[str, ...]:
        return (f"profed_{kind}_crop", f"profed_{kind}_keep_private", f"profed_remove_{kind}")

    def sent(files: dict) -> dict:
        return {"data": {**data,
                         **{name: str(form[name]) for kind in changed(form) for name in names(kind) if form.get(name)}},
                **({"files": files} if files else {})}

    return sent({kind: (form[kind].filename, await form[kind].read(), form[kind].content_type)
                 for kind, uploaded in changed(form).items()
                 if uploaded})


def explanations() -> dict[str, str]:
    return {"unsupported_media_type": "Pictures have to be JPEG, PNG, WebP or GIF files. Please choose another file.",
            "file_too_large": "The picture is too large for this server. Please choose a smaller file.",
            "invalid_image": "The picture could not be read. Please choose another file.",
            "invalid_crop": "The chosen part does not fit the picture. Please choose it again."}


def problem(response) -> Optional[str]:
    def explained(detail) -> Optional[str]:
        return explanations().get(detail) if isinstance(detail, str) else None

    return explained(response.json().get("detail")) if response.status_code == 422 else None


def recent(session: dict) -> dict:
    return {kind: entry
            for kind, entry in session.get("pictures", {}).get("saved", {}).items()
            if session["pictures"]["until"] > time.time()}


def remembered(session: dict, saved: dict[str, dict]) -> dict:
    return {**session, "pictures": {"saved": {**recent(session), **saved}, "until": time.time() + patience()}}


def after_saving(session: dict, form, account: dict) -> dict:
    def outdated(kind: str) -> list[str]:
        return list(dict.fromkeys([*recent(session).get(kind, {}).get("outdated", []),
                                   str(form.get(f"shown_{kind}", "")),
                                   *([session.get("avatar") or ""] if kind == "avatar" else [])]))

    def known() -> dict:
        return (remembered(session,
                           {kind: {"outdated": outdated(kind), "shown": account.get(kind), "scaling": uploaded}
                            for kind, uploaded in changed(form).items()})
                if changed(form) else
                session)

    def faced(following: dict) -> dict:
        return {**following,
                "display_name": account["display_name"],
                "avatar": current(following, account).get("avatar")}

    return faced(known())


def after_creating(session: dict, account: dict) -> dict:
    return (remembered(session, {"avatar": {"outdated": [], "shown": account["avatar"], "scaling": True}})
            if is_picture(account.get("avatar")) else
            session)


def current(session: dict, account: dict) -> dict:
    def latest(entry: dict, stated: Optional[str]) -> Optional[str]:
        return entry["shown"] if (stated or "") in entry["outdated"] else stated

    return {**account, **{kind: latest(entry, account.get(kind)) for kind, entry in recent(session).items()}}


def is_scaling(session: dict) -> bool:
    return recent(session).get("avatar", {}).get("scaling", False)


def after_scaling(session: dict, avatar: Optional[str]) -> dict:
    def finished(entry: dict) -> dict:
        return (remembered({**session, "avatar": avatar}, {"avatar": {**entry, "scaling": False}})
                if avatar not in (None, entry["shown"], *entry["outdated"]) else
                session)

    return finished(recent(session)["avatar"])

