# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from typing import Annotated, Callable, Optional
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import JSONResponse

from profed.components.api.c2s.oauth.projection import register_token
from profed.components.api.c2s.oauth.service import issue_token
from profed.components.api.c2s.shared.actors import storage as actors
from profed.components.api.c2s.shared.auth import current_token, current_user, person_of
from profed.components.api.c2s.shared.media import pictures
from profed.components.api.c2s.shared.organizations import storage
from profed.components.api.c2s.shared.organizations.acting import membership
from profed.components.api.c2s.shared.organizations.offered import avatar_of, face, offered, pictured
from profed.core.media_storage import init_media_storage
from profed.countries import choices as country_choices
from profed.handles import is_marked_as_organization, moderation_handle, new_organization_id
from profed.http.signatures import generate_key_pair
from profed.industries import tree
from profed.languages import choices as language_choices

from . import profile, rights, start
from .editing import kept_pictures, located, published, revised, validated
from .naming import claim_on, handle_for, lock_days, refused


router = APIRouter()


async def init(config: dict) -> None:
    await init_media_storage()
    await start.established()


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
            "avatar": avatar_of(await pictured(row["id"])),
            "roles": roles}


def shown_offer(row: dict) -> dict:
    return {"offer": row["offer"],
            "initiator": row["initiator"],
            "to": ({"user": row["recipient_user"]}
                   if row["recipient_user"] is not None else
                   {"organization": row["recipient_organization"], "handle": row["recipient_handle"]})}


@router.get("/organizations")
async def listed(claims: Annotated[dict, Depends(current_user)]) -> list[dict]:
    username = person_of(claims)
    store = await storage.storage()

    return [{**await summary(row, ["owner", *row["roles"]] if row["owner"] else list(row["roles"])),
             "rights": await granted(store, username, row)}
            for row in (await store.children_for(claims["organization"], username)
                        if claims.get("organization") else
                        await store.mine(username))]


@router.get("/organizations/offers")
async def offers(claims: Annotated[dict, Depends(current_user)]) -> list[dict]:
    return [{"organization": {**await summary(row, []), "segment": row["segment"]}, **shown_offer(row)}
            for row in await (await storage.storage()).offers_for(person_of(claims))
            if claims.get("organization") in (None, row["recipient_organization"])]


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

    async def above(parent: Optional[str]) -> Optional[dict]:
        return await permitted(username, await existing(parent), rights.authority) if parent else None

    async def founded(organization_id: str, handle: str, owner: dict, message_id: UUID, keys: tuple[str, str]) -> dict:
        def payload() -> dict:
            return {"by": username,
                    "segment": segment(),
                    "owner": owner,
                    **named(),
                    "public_key_pem": keys[0],
                    "private_key_pem": keys[1]}

        return ({"id": organization_id, "handle": handle}
                if await published("founded", organization_id, payload(), message_id) is not None else
                refused(409, "name_taken"))

    async def placed(parent: Optional[dict]) -> dict:
        return await founded(new_organization_id(),
                             handle_for(segment(), parent),
                             {"organization": parent["id"]} if parent else {"user": username},
                             await claim_on(segment(), parent["id"] if parent else None),
                             generate_key_pair())

    return await placed(await above(str(form.get("parent") or "") or claims.get("organization")))


def cached(content: list) -> JSONResponse:
    return JSONResponse(content, headers={"Cache-Control": "public, max-age=86400"})


@router.get("/industries")
async def industries() -> JSONResponse:
    return cached(tree())


@router.get("/countries")
async def countries() -> JSONResponse:
    return cached(country_choices())


@router.get("/languages")
async def languages() -> JSONResponse:
    return cached(language_choices())


async def granted(store, username: str, row: dict) -> list[str]:
    def unless_moderating(right: Callable) -> Callable:
        async def permits(store, username: str, row: dict) -> bool:
            return row["handle"] != moderation_handle() and await right(store, username, row)

        return permits

    return [name
            for name, permits in (("edit", membership),
                                  ("manage", rights.authority),
                                  ("rename", unless_moderating(rights.ownership)),
                                  ("dispose", unless_moderating(rights.disposal)))
            if await permits(store, username, row)]


@router.get("/organizations/{organization_id}")
async def organization(organization_id: str, claims: Annotated[dict, Depends(current_user)]) -> dict:
    username = person_of(claims)

    async def owner(store, row: dict) -> dict:
        async def above(parent: Optional[dict]) -> dict:
            return {"organization": row["owner_organization"], "handle": parent["handle"] if parent else None}

        return ({"user": row["owner_user"]}
                if row["owner_organization"] is None else
                await above(await store.organization(row["owner_organization"])))

    async def managed(store, row: dict) -> dict:
        return {"roles": [{**entry, **await face(entry["username"], entry["username"])}
                          for entry in await store.roles(row["id"])],
                "suborganizations": [{"id": child["id"],
                                      "handle": child["handle"],
                                      **await face(child["id"], child["handle"], child["profile"].get("name"))}
                                     for child in await store.children(row["id"])]}

    async def handed_over(store, row: dict) -> dict:
        def shown(offer: Optional[dict]) -> dict:
            return {"offer": shown_offer(offer) if offer is not None else None}

        return shown(await store.offer(row["id"]))

    async def detailed(store, row: dict, permitted_here: list[str]) -> dict:
        return {"id": row["id"],
                "handle": row["handle"],
                "segment": row["segment"],
                "name_lock_days": lock_days(),
                "owner": await owner(store, row),
                "avatar": avatar_of(await pictured(row["id"])),
                "profile": profile.shown(row["profile"]),
                "my_roles": sorted(await store.roles_in(username, row["id"])),
                "rights": permitted_here,
                **(await managed(store, row) if "manage" in permitted_here else {}),
                **(await handed_over(store, row) if {"manage", "dispose"} & set(permitted_here) else {})}

    async def answered(store, row: dict) -> dict:
        return await detailed(store, row, await granted(store, username, row))

    return await answered(await storage.storage(), await existing(organization_id))


@router.patch("/organizations/{organization_id}")
async def edit(organization_id: str, request: Request, claims: Annotated[dict, Depends(current_user)]) -> dict:
    username = person_of(claims)
    row = await permitted(username, await existing(organization_id), membership)
    form = await request.form()
    requested = located(row, validated(form))
    changes = await revised(row, username, requested, await kept_pictures(row, claims, await pictures.submitted(form)))

    return {"id": row["id"], "handle": row["handle"], "profile": profile.shown({**row["profile"], **changes})}


@router.put("/organizations/{organization_id}/name", status_code=202)
async def rename(organization_id: str, request: Request, claims: Annotated[dict, Depends(current_user)]) -> dict:
    username = person_of(claims)
    row = await permitted(username, await existing(organization_id), rights.ownership)
    segment = str((await request.form()).get("name", "")).strip()

    async def above() -> Optional[dict]:
        return await existing(row["owner_organization"]) if row["owner_organization"] is not None else None

    def payload() -> dict:
        return {"by": username,
                "segment": segment,
                **({"parent": row["owner_organization"]} if row["owner_organization"] is not None else {})}

    async def renamed(handle: str) -> dict:
        return ({"id": row["id"], "handle": handle}
                if await published("renamed",
                                   row["id"],
                                   payload(),
                                   await claim_on(segment, row["owner_organization"])) is not None else
                refused(409, "name_taken"))

    if row["handle"] == moderation_handle():
        refused(422, "moderation_organization")
    if segment == row["segment"]:
        refused(422, "same_name")

    return await renamed(handle_for(segment, await above()))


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
    store = await storage.storage()
    offered = uuid4().hex

    async def taking_in(target: Optional[dict]) -> dict:
        return (refused(404, "unknown_organization")
                if target is None else
                refused(422, "circular")
                if await store.is_circular(row["id"], target["id"]) else
                {"organization": target["id"]})

    async def recipient(name: str) -> dict:
        return (await taking_in(await store.by_handle(name))
                if is_marked_as_organization(name) else
                {"user": name}
                if await known_user(name) else
                refused(404, "unknown_user"))

    def current_owner() -> dict:
        return ({"user": row["owner_user"]}
                if row["owner_organization"] is None else
                {"organization": row["owner_organization"]})

    def changing(to: dict) -> dict:
        return to if to != current_owner() else refused(422, "already_owner")

    async def published_to(to: dict) -> dict:
        await published("transfer_offered", row["id"], {"by": username, "offer": offered, "to": to})
        return {"offer": offered}

    if row["handle"] == moderation_handle():
        refused(422, "moderation_organization")

    return await published_to(changing(await recipient(str((await request.form()).get("to", "")).strip())))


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


async def answerable(username: str, organization_id: str) -> dict:
    async def answers(store, current: dict) -> bool:
        return (current["recipient_user"] == username
                if current["recipient_organization"] is None else
                await rights.authority(store, username, await existing(current["recipient_organization"])))

    async def permitted_to_answer(current: dict) -> dict:
        return current if await answers(await storage.storage(), current) else refused(404, "no_offer")

    return await permitted_to_answer(await pending(organization_id))


@router.post("/organizations/{organization_id}/transfer/accept", status_code=202)
async def accept(organization_id: str, request: Request, claims: Annotated[dict, Depends(current_user)]) -> dict:
    username = person_of(claims)
    row = await existing(organization_id)
    current = await answerable(username, row["id"])
    parent = current["recipient_organization"]
    segment = str((await request.form()).get("name", "")).strip() or row["segment"]

    def payload(to: dict, **place) -> dict:
        return {"by": username, "offer": current["offer"], "initiator": current["initiator"], "to": to, **place}

    async def sent() -> Optional[UUID]:
        return (await published("transfer_accepted", row["id"], payload({"user": username}))
                if (parent, segment) == (row["owner_organization"], row["segment"]) else
                await published("transfer_accepted",
                                row["id"],
                                payload({"organization": parent} if parent is not None else {"user": username},
                                        segment=segment),
                                await claim_on(segment, parent)))

    async def answered(handle: str) -> dict:
        return {"id": row["id"], "handle": handle} if await sent() is not None else refused(409, "name_taken")

    return await answered(handle_for(segment, await existing(parent) if parent is not None else None))


@router.post("/organizations/{organization_id}/transfer/decline")
async def decline(organization_id: str, claims: Annotated[dict, Depends(current_user)]):
    username = person_of(claims)
    row = await existing(organization_id)

    await published("transfer_declined",
                    row["id"],
                    {"by": username, "offer": (await answerable(username, row["id"]))["offer"]})
    return accepted()


@router.delete("/organizations/{organization_id}")
async def delete(organization_id: str, claims: Annotated[dict, Depends(current_user)]):
    username = person_of(claims)
    row = await permitted(username, await existing(organization_id), rights.disposal)

    if row["handle"] == moderation_handle():
        refused(422, "moderation_organization")

    await published("deleted", row["id"], {"by": username})
    return accepted()

