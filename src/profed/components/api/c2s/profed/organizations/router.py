# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from typing import Annotated, Callable, NoReturn, Optional
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Request, Response

from profed.components.api.c2s.oauth.projection import register_token
from profed.components.api.c2s.oauth.service import issue_token
from profed.components.api.c2s.shared.actors import storage as actors
from profed.components.api.c2s.shared.auth import current_token, current_user, person_of
from profed.components.api.c2s.shared.organizations import storage
from profed.components.api.c2s.shared.organizations.acting import membership
from profed.components.api.c2s.shared.organizations.offered import avatar_of, offered, pictured
from profed.handles import is_marked_as_organization, moderation_handle, organization_handle, valid_segment
from profed.http.signatures import generate_key_pair
from profed.topics.organizations_topic import founding

from . import profile, rights, start
from .editing import published, revised, validated


router = APIRouter()


async def init(config: dict) -> None:
    await start.established()


def refused(status_code: int, detail: str) -> NoReturn:
    raise HTTPException(status_code=status_code, detail=detail)


def accepted() -> Response:
    return Response(status_code=202)


async def existing(organization_id: str) -> dict:
    def known(row: Optional[dict]) -> dict:
        return row if row is not None else refused(404, "unknown_organization")

    return known(await (await storage.storage()).organization(organization_id))


async def permitted(username: str, organization: dict, right: Callable) -> dict:
    return (organization if await right(await storage.storage(), username, organization) else
            refused(403, "not_permitted"))


async def known_user(username: str) -> bool:
    return not is_marked_as_organization(username) and await (await actors.storage()).fetch(username) is not None


async def summary(row: dict, roles: list[str]) -> dict:
    return {"id": row["id"],
            "handle": row["handle"],
            "name": row["profile"].get("name"),
            "avatar": avatar_of(await pictured(row["handle"])),
            "roles": roles}


def owner_of(row: dict) -> dict:
    return {"user": row["owner_user"]} if row["owner_user"] is not None else {"organization": row["owner_organization"]}


@router.get("/organizations")
async def mine(claims: Annotated[dict, Depends(current_user)]) -> list[dict]:
    return [await summary(row, ["owner", *row["roles"]] if row["owner"] else list(row["roles"]))
            for row in await (await storage.storage()).mine(person_of(claims))]


@router.get("/organizations/offers")
async def offers(claims: Annotated[dict, Depends(current_user)]) -> list[dict]:
    return [{"organization": await summary(row, []), "offer": row["offer"], "initiator": row["initiator"]}
            for row in await (await storage.storage()).offers_for(person_of(claims))]


@router.get("/identities")
async def identities(claims: Annotated[dict, Depends(current_user)]) -> list[dict]:
    return [{**identity, "active": identity["identity"] == claims.get("organization", "person")}
            for identity in await offered(person_of(claims))]


@router.post("/organizations", status_code=202)
async def found(request: Request, claims: Annotated[dict, Depends(current_user)]) -> dict:
    username = person_of(claims)
    form = await request.form()

    def segment() -> str:
        return str(form.get("name", "")).strip()

    def named() -> dict:
        return {"name": str(form["display_name"]).strip()} if str(form.get("display_name", "")).strip() else {}

    async def above() -> Optional[dict]:
        return (await permitted(username, await existing(str(form["parent"])), rights.authority)
                if form.get("parent") else
                None)

    async def founded(organization_id: str, handle: str, owner: dict, keys: tuple[str, str]) -> dict:
        def payload() -> dict:
            return {"by": username,
                    "handle": handle,
                    "owner": owner,
                    **named(),
                    "public_key_pem": keys[0],
                    "private_key_pem": keys[1]}

        return ({"id": organization_id, "handle": handle}
                if await published("founded", organization_id, payload(), founding(handle)) is not None else
                refused(409, "name_taken"))

    async def placed(parent: Optional[dict]) -> dict:
        def handle() -> str:
            return organization_handle(segment(), parent["handle"] if parent else None)

        return (await founded(uuid4().hex,
                              handle(),
                              {"organization": parent["id"]} if parent else {"user": username},
                              generate_key_pair())
                if handle() != moderation_handle() else
                refused(422, "reserved_name"))

    return await placed(await above()) if valid_segment(segment()) else refused(422, "invalid_name")


@router.get("/organizations/{organization_id}")
async def organization(organization_id: str, claims: Annotated[dict, Depends(current_user)]) -> dict:
    username = person_of(claims)

    async def detailed(store, row: dict) -> dict:
        return {"id": row["id"],
                "handle": row["handle"],
                "owner": owner_of(row),
                "profile": profile.shown(row["profile"]),
                "my_roles": sorted(await store.roles_in(username, row["id"])),
                **({"roles": await store.roles(row["id"]), "offer": await store.offer(row["id"])}
                   if await rights.authority(store, username, row) else
                   {})}

    return await detailed(await storage.storage(), await existing(organization_id))


@router.patch("/organizations/{organization_id}")
async def edit(organization_id: str, request: Request, claims: Annotated[dict, Depends(current_user)]) -> dict:
    username = person_of(claims)
    row = await permitted(username, await existing(organization_id), membership)
    changes = await revised(row, username, validated(await request.form()))

    return {"id": row["id"], "handle": row["handle"], "profile": profile.shown({**row["profile"], **changes})}


@router.post("/organizations/{organization_id}/token")
async def token(organization_id: str, entry: Annotated[dict, Depends(current_token)]) -> dict:
    async def issued(row: dict) -> dict:
        def answered(access_token: str, issued_entry: dict) -> dict:
            register_token(access_token, issued_entry)
            return {"access_token": access_token,
                    "token_type": "Bearer",
                    "organization": {"id": row["id"], "handle": row["handle"]}}

        return answered(*await issue_token(entry["client_id"], entry["username"], row["id"], entry["token"]))

    return (await issued(await permitted(entry["username"], await existing(organization_id), membership))
            if not entry.get("organization") else
            refused(403, "person_token_required"))


@router.put("/organizations/{organization_id}/roles/{user}/{role}")
async def grant(organization_id: str, user: str, role: str, claims: Annotated[dict, Depends(current_user)]):
    username = person_of(claims)
    row = await permitted(username, await existing(organization_id), rights.authority)

    if role not in ("manager", "member"):
        refused(422, "unknown_role")
    if not await known_user(user):
        refused(404, "unknown_user")
    if role not in await (await storage.storage()).roles_in(user, row["id"]):
        await published("role_granted", row["id"], {"by": username, "user": user, "role": role})

    return accepted()


@router.delete("/organizations/{organization_id}/roles/{user}/{role}")
async def revoke(organization_id: str, user: str, role: str, claims: Annotated[dict, Depends(current_user)]):
    username = person_of(claims)
    row = await permitted(username, await existing(organization_id), rights.authority)

    if role in await (await storage.storage()).roles_in(user, row["id"]):
        await published("role_revoked", row["id"], {"by": username, "user": user, "role": role})

    return accepted()


@router.post("/organizations/{organization_id}/transfer", status_code=202)
async def offer(organization_id: str, request: Request, claims: Annotated[dict, Depends(current_user)]) -> dict:
    username = person_of(claims)
    row = await permitted(username, await existing(organization_id), rights.disposal)
    recipient = str((await request.form()).get("to", "")).strip()
    offered = uuid4().hex

    if row["handle"] == moderation_handle():
        refused(422, "moderation_organization")
    if row["owner_user"] is None:
        refused(422, "suborganizations_move")
    if recipient == row["owner_user"]:
        refused(422, "already_owner")
    if not await known_user(recipient):
        refused(404, "unknown_user")

    await published("transfer_offered", row["id"], {"by": username, "offer": offered, "to": {"user": recipient}})
    return {"offer": offered}


async def pending(organization_id: str) -> dict:
    def open_offer(current: Optional[dict]) -> dict:
        return current if current is not None else refused(404, "no_offer")

    return open_offer(await (await storage.storage()).offer(organization_id))


@router.delete("/organizations/{organization_id}/transfer")
async def withdraw(organization_id: str, claims: Annotated[dict, Depends(current_user)]):
    username = person_of(claims)
    row = await permitted(username, await existing(organization_id), rights.disposal)

    await published("transfer_withdrawn", row["id"], {"by": username, "offer": (await pending(row["id"]))["offer"]})
    return accepted()


async def answered(event_type: str, organization_id: str, username: str, details: Callable[[dict], dict]) -> Response:
    def payload(current: dict) -> dict:
        return {"by": username, "offer": current["offer"], **details(current)}

    async def addressed(current: dict) -> Response:
        return (accepted()
                if (current["recipient"] == username and
                    await published(event_type, organization_id, payload(current))) else
                refused(404, "no_offer"))

    return await addressed(await pending((await existing(organization_id))["id"]))


@router.post("/organizations/{organization_id}/transfer/accept")
async def accept(organization_id: str, claims: Annotated[dict, Depends(current_user)]):
    def initiated(current: dict) -> dict:
        return {"initiator": current["initiator"]}

    return await answered("transfer_accepted", organization_id, person_of(claims), initiated)


@router.post("/organizations/{organization_id}/transfer/decline")
async def decline(organization_id: str, claims: Annotated[dict, Depends(current_user)]):
    def plain(current: dict) -> dict:
        return {}

    return await answered("transfer_declined", organization_id, person_of(claims), plain)


@router.delete("/organizations/{organization_id}")
async def delete(organization_id: str, claims: Annotated[dict, Depends(current_user)]):
    username = person_of(claims)
    row = await permitted(username, await existing(organization_id), rights.disposal)

    if row["handle"] == moderation_handle():
        refused(422, "moderation_organization")

    for below in await (await storage.storage()).subtree(row["id"]):
        await published("deleted", below, {"by": username})

    return accepted()

