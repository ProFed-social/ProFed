# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import uuid
from typing import Annotated, NoReturn, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.encoders import jsonable_encoder
from starlette.datastructures import FormData

from profed.components.api.c2s.profed.organizations.editing import kept_pictures, mastodon_keys, revised, validated
from profed.components.api.c2s.shared.activities import publish_activity, publish_raw_activity
from profed.components.api.c2s.shared.auth import (acting_url,
                                                   claimed_username,
                                                   current_user,
                                                   current_user_optional,
                                                   recorded_person,
                                                   refused)
from profed.components.api.c2s.shared.follows.storage import storage as follows_storage
from profed.components.api.c2s.shared.known_accounts.service import (lookup_by_id,
                                                                     lookup_by_acct,
                                                                     lookup_by_actor_url,
                                                                     with_relatives,
                                                                     with_software,
                                                                     with_successor)
from profed.components.api.c2s.shared.media import pictures
from profed.components.api.c2s.shared.organizations import storage as organizations_storage
from profed.components.api.c2s.shared.pagination import paginated
from profed.components.api.c2s.shared.statuses import as_objects, service
from profed.components.api.c2s.v1.accounts.credentials import profile
from profed.components.api.c2s.v1.accounts.credentials.service import credential_account
from profed.components.api.c2s.v1.accounts.preferences.storage import storage as preferences_storage
from profed.components.api.c2s.v1.accounts.statuses.storage import storage as user_statuses_storage
from profed.components.api.http import MastodonJSONResponse, not_found_if_none
from profed.core.message_bus import message_bus
from profed.identity import actor_url_from_username, domain as instance_domain, username_from_actor_url
from profed.languages import is_supported
from profed.models.activity_pub import AcceptActivity, Activity, RejectActivity
from profed.models.mastodon import Relationship, Account
from profed.sanitize import skip_source
from profed.topics.preferences_topic import privacy_values


router = APIRouter()
active = False


def init(config: dict) -> None:
    global active
    active = True


@router.get("/accounts/verify_credentials")
async def verify_credentials(claims: Annotated[dict, Depends(current_user)]):
    username = claims.get("preferred_username") or claims.get("sub")

    if not username:
        raise HTTPException(status_code=401, detail="invalid_token")

    account = not_found_if_none(await credential_account(username), "account_not_found")

    return MastodonJSONResponse(jsonable_encoder(account), skip=skip_source)


@router.get("/accounts/relationships")
async def relationships(account_ids: list[str] = Query(default=[], alias="id[]"),
                        claims: Annotated[dict, Depends(current_user)] = None):
    username = claims.get("preferred_username") or claims.get("sub")
    if not username:
        raise HTTPException(status_code=401, detail="invalid_token")

    async def _resolve_account_id(query):
        account = await _resolve_account(query, {})
        if account is not None:
            return int(account.id)
        return None

    resolved = {query: account_id
                async for query, account_id in ((q, int(q) if q.isdigit() else await _resolve_account_id(q))
                                                for q in account_ids)
                if account_id is not None}

    flags = await (await follows_storage()).relationships(acting_url(claims), list(resolved.values()))
    return [Relationship(id=str(resolved[query]),
                         following=flags[resolved[query]]["following"],
                         requested=flags[resolved[query]]["requested"],
                         followed_by=flags[resolved[query]]["followed_by"])
            for query in account_ids if query in resolved]


async def _resolve_account(query: str, config: dict) -> Account | None:
    return (await lookup_by_actor_url(query, config)
            if query.startswith("https://") else
            await lookup_by_id(int(query), config)
            if query.isdigit() else
            await lookup_by_acct(f"{query}@{instance_domain()}" if "@" not in query else query, config) or
            (await lookup_by_acct(query, config) if "@" not in query else None))


async def _with_counts(account: Account) -> Account:
    async def counted(actor_url: str) -> Account:
        follows = await follows_storage()
        statuses = await user_statuses_storage()
        return account.model_copy(update={"statuses_count": await statuses.count(username_from_actor_url(actor_url)),
                                          "followers_count": await follows.count_followers(actor_url),
                                          "following_count": await follows.count_following(actor_url)})

    return (await counted(account.uri or account.url)
            if account.acct.endswith("@" + instance_domain()) else
            account)


async def publish_follower_edge(event_type: str, edge: str, claims: dict, **details: str) -> None:
    async with message_bus().topic("followers").publish() as publish:
        await publish(event_type=event_type, object_id=edge, payload={**details, **recorded_person(claims)})


@router.post("/accounts/{account_id}/follow")
async def follow(account_id: str, claims: Annotated[dict, Depends(current_user)]):
    async def requested(actor_url: str, account: Account, follow_id: str) -> dict:
        await publish_follower_edge("requested",
                                    f"{actor_url}|{account.uri or account.url}",
                                    claims,
                                    follow_activity_id=follow_id)
        await publish_raw_activity("Follow",
                                   follow_id,
                                   claims,
                                   {"actor": actor_url, "object": account.uri or account.url})
        return {"id": account.id, "following": False, "requested": True}

    async def towards(actor_url: str, account: Account) -> dict:
        return await requested(actor_url, account, f"{actor_url}#follows/{uuid.uuid4()}")

    return await towards(acting_url(claims),
                         not_found_if_none(await _resolve_account(account_id, {}), "account_not_found"))


@router.get("/accounts/familiar_followers")
async def familiar_followers(account_ids: list[str] = Query(default=[], alias="id[]"),
                             claims: Annotated[dict, Depends(current_user)] = None):
    return []


@router.get("/accounts/{account_id}/featured_tags")
async def featured_tags(account_id: str):
    return []


def _viewer(claims: dict | None) -> str | None:
    return (actor_url_from_username(claims.get("preferred_username") or claims.get("sub"))
            if claims else
            None)


@router.get("/accounts/{account_id}/statuses")
@paginated()
async def account_statuses(account_id: str,
                           limit: int = Query(default=20, ge=1, le=40),
                           max_id: Optional[str] = Query(default=None),
                           since_id: Optional[str] = Query(default=None),
                           claims: Annotated[dict | None, Depends(current_user_optional)] = None):
    account = not_found_if_none(await _resolve_account(account_id, {}))

    return await service.make_statuses(await (await as_objects.storage()).fetch_by_actor(account.uri or account.url,
                                                                                         limit=limit,
                                                                                         max_id=max_id,
                                                                                         since_id=since_id,
                                                                                         viewer=_viewer(claims)),
                                       _viewer(claims))


@router.post("/accounts/{account_id}/unfollow")
async def unfollow(account_id: str, claims: Annotated[dict, Depends(current_user)]):
    async def undone(actor_url: str, target_url: str, follow_id: str) -> None:
        await publish_raw_activity("Undo",
                                   f"{actor_url}#unfollows/{uuid.uuid4()}",
                                   claims,
                                   {"actor": actor_url,
                                    "object": {"id": follow_id,
                                               "type": "Follow",
                                               "actor": actor_url,
                                               "object": target_url}})
        await publish_follower_edge("deleted", f"{actor_url}|{target_url}", claims)

    async def followed_id(actor_url: str, account: Account) -> str:
        async def stored() -> Optional[dict]:
            return await (await follows_storage()).get(actor_url, account.uri or account.url)

        return (await stored() or {}).get("follow_activity_id") or f"{actor_url}#follows/{account.id}"

    async def stopped(actor_url: str, account: Account) -> dict:
        await undone(actor_url, account.uri or account.url, await followed_id(actor_url, account))
        return {"id": account.id, "following": False, "requested": False}

    return await stopped(acting_url(claims),
                         not_found_if_none(await _resolve_account(account_id, {}), "account_not_found"))


async def detailed(account: Optional[Account]):
    known_account = not_found_if_none(account, "account_not_found")
    return await _with_counts(await with_software(await with_relatives(await with_successor(known_account))))


@router.get("/accounts/lookup")
async def lookup(acct: str, claims: Annotated[dict | None, Depends(current_user_optional)] = None):
    return await detailed(await _resolve_account(acct, {}))


@router.get("/accounts/{account_id}")
async def get_account(account_id: str, claims: Annotated[dict | None, Depends(current_user_optional)] = None):
    return await detailed(await _resolve_account(account_id, {}))


async def known(actor_urls: list[str]) -> list[Account]:
    return [account for url in actor_urls if (account := await _resolve_account(url, {})) is not None]


@router.get("/accounts/{account_id}/followers")
async def account_followers(account_id: str, claims: Annotated[dict, Depends(current_user)]):
    account = not_found_if_none(await _resolve_account(account_id, {}), "account_not_found")

    return await known(await (await follows_storage()).get_followers(account.uri or account.url))


@router.get("/accounts/{account_id}/following")
async def account_following(account_id: str, claims: Annotated[dict, Depends(current_user)]):
    account = not_found_if_none(await _resolve_account(account_id, {}), "account_not_found")

    return await known(await (await follows_storage()).get_following(account.uri or account.url))


@router.post("/accounts/{account_id}/block")
async def block_account(account_id: str, claims: Annotated[dict, Depends(current_user)]):
    return Relationship(id=account_id, blocking=True)


@router.post("/accounts/{account_id}/unblock")
async def unblock_account(account_id: str, claims: Annotated[dict, Depends(current_user)]):
    return Relationship(id=account_id, blocking=False)


@router.post("/accounts/{account_id}/mute")
async def mute_account(account_id: str, claims: Annotated[dict, Depends(current_user)]):
    return Relationship(id=account_id, muting=True)


@router.post("/accounts/{account_id}/unmute")
async def unmute_account(account_id: str, claims: Annotated[dict, Depends(current_user)]):
    return Relationship(id=account_id, muting=False)


@router.get("/blocks")
async def get_blocks(claims: Annotated[dict, Depends(current_user)], limit: int = Query(default=40, ge=1, le=80)):
    return []


@router.get("/mutes")
async def get_mutes(claims: Annotated[dict, Depends(current_user)], limit: int = Query(default=40, ge=1, le=80)):
    return []


@router.get("/follow_requests")
async def get_follow_requests(claims: Annotated[dict, Depends(current_user)],
                              limit: int = Query(default=40, ge=1, le=80)):
    username = claims.get("preferred_username") or claims.get("sub")
    if not username:
        raise HTTPException(status_code=401, detail="invalid_token")

    requests = await (await follows_storage()).follow_requests(acting_url(claims))
    return [account
            for account in [await lookup_by_acct(row["follower"])
                            for row in requests[:limit]]
            if account is not None]


async def decided_follow_request(account_id: str, claims: dict, decision: str) -> Relationship:
    def response(actor_url: str, requester_url: str, follow_id: str) -> Activity:
        def answered(kind: type[AcceptActivity] | type[RejectActivity]) -> Activity:
            return kind(id=f"{follow_id}#{decision}/",
                        actor=actor_url,
                        object={"id": follow_id, "type": "Follow", "actor": requester_url, "object": actor_url})

        return answered(AcceptActivity if decision == "accepted" else RejectActivity)

    async def federated(actor_url: str, requester: Account, edge: Optional[dict]) -> None:
        if not requester.acct.endswith("@" + instance_domain()):
            await publish_activity(claims,
                                   response(actor_url,
                                            requester.uri or requester.url,
                                            (edge or {}).get("follow_activity_id") or
                                            f"{requester.uri or requester.url}#follows/unknown"))

    async def answered_to(actor_url: str, requester: Account, edge: Optional[dict]) -> Relationship:
        await publish_follower_edge(decision, f"{requester.uri or requester.url}|{actor_url}", claims)
        await federated(actor_url, requester, edge)
        return Relationship(id=account_id, followed_by=decision == "accepted")

    async def asked_by(actor_url: str, requester: Account) -> Relationship:
        return await answered_to(actor_url,
                                 requester,
                                 await (await follows_storage()).get(requester.uri or requester.url, actor_url))

    return await asked_by(acting_url(claims),
                          not_found_if_none(await lookup_by_id(int(account_id), {}) if account_id.isdigit() else None,
                                            "account_not_found"))


@router.post("/follow_requests/{account_id}/authorize")
async def authorize_follow_request(account_id: str, claims: Annotated[dict, Depends(current_user)]):
    return await decided_follow_request(account_id, claims, "accepted")


@router.post("/follow_requests/{account_id}/reject")
async def reject_follow_request(account_id: str, claims: Annotated[dict, Depends(current_user)]):
    return await decided_follow_request(account_id, claims, "rejected")


@router.get("/preferences")
async def get_preferences(claims: Annotated[dict, Depends(current_user)]):
    username = claims.get("preferred_username") or claims.get("sub")
    prefs = await (await preferences_storage()).get(username)
    return {"posting:default:visibility": prefs["privacy"],
            "posting:default:sensitive": prefs["sensitive"],
            "posting:default:language": prefs["language"],
            "reading:expand:media": "default",
            "reading:expand:spoilers": False}


def preferences_delta(form) -> dict:
    def refused(detail: str) -> NoReturn:
        raise HTTPException(status_code=422, detail=detail)

    def privacy(value: str) -> str:
        return value if value in privacy_values() else refused("invalid_privacy")

    def language(value: str) -> str:
        return value if is_supported(value) else refused("invalid_language")

    return {**({"privacy": privacy(form["source[privacy]"])} if form.get("source[privacy]") is not None else {}),
            **({"sensitive": str(form["source[sensitive]"]).lower() in ("true", "1", "on", "yes")}
               if form.get("source[sensitive]") is not None else
               {}),
            **({"language": language(form["source[language]"])} if form.get("source[language]") else {})}


async def kept_preferences(username: str, preferences: dict, **recorded: str) -> None:
    if preferences:
        async with message_bus().topic("preferences").publish() as publish:
            await publish(event_type="updated", object_id=username, payload={**preferences, **recorded})


def organization_keys() -> tuple[str, ...]:
    return ("display_name", "note", "fields")


async def organizational_credentials(form, claims: dict):
    async def saved(account: Optional[Account], row: dict, preferences: dict, changes: dict):
        def edited() -> dict:
            return {key: value
                    for key, value in profile.submitted(form, row["handle"]).items()
                    if key in organization_keys()}

        images = await kept_pictures(row, claims, await pictures.submitted(form))
        await revised(row, claims["person"], changes, images)
        await kept_preferences(claims["preferred_username"], preferences, **recorded_person(claims))
        return (Response(status_code=202)
                if account is None else
                profile.answered(account, edited(), preferences).model_copy(update=pictures.shown(images)))

    return await saved(await credential_account(claims["preferred_username"]),
                       await (await organizations_storage.storage()).organization(claims["organization"]) or refused(),
                       preferences_delta(form),
                       validated(form, mastodon_keys()))


async def personal_credentials(form, username: str):
    async def written(events: list[tuple[str, dict]]) -> None:
        if events:
            async with message_bus().topic("users").publish() as publish:
                for event_type, payload in events:
                    await publish(event_type=event_type,
                                  object_id=username,
                                  payload=payload,
                                  message_id=profile.creation(username) if event_type == "created" else None)

    async def scaling_finished(result: dict) -> None:
        await written([("image_scaled", result)])

    async def saved(account: Optional[Account], preferences: dict, edited: dict):
        images = await pictures.stored(await pictures.submitted(form), username)
        await kept_preferences(username, preferences)
        await written(profile.with_pictures(profile.events(edited, account, username), images, account))
        pictures.scaled_later(images, scaling_finished)
        return (Response(status_code=202)
                if account is None else
                profile.answered(account, edited, preferences).model_copy(update=pictures.shown(images)))

    return await saved(await credential_account(username), preferences_delta(form), profile.submitted(form, username))


async def edited_credentials(form, claims: dict):
    return await (organizational_credentials(form, claims)
                  if claims.get("organization") else
                  personal_credentials(form, claimed_username(claims)))


@router.patch("/accounts/update_credentials")
async def update_credentials(request: Request, claims: Annotated[dict, Depends(current_user)]):
    return await edited_credentials(await request.form(), claims)


async def without_picture(kind: str, claims: dict):
    not_found_if_none(await credential_account(claimed_username(claims)), "account_not_found")
    return await edited_credentials(FormData([(f"profed_remove_{kind}", "true")]), claims)


@router.delete("/profile/avatar")
async def delete_avatar(claims: Annotated[dict, Depends(current_user)]):
    return await without_picture("avatar", claims)


@router.delete("/profile/header")
async def delete_header(claims: Annotated[dict, Depends(current_user)]):
    return await without_picture("header", claims)


@router.get("/featured_tags")
async def get_featured_tags(claims: Annotated[dict, Depends(current_user)]):
    return []


@router.get("/followed_tags")
async def get_followed_tags(claims: Annotated[dict, Depends(current_user)]):
    return []


@router.get("/suggestions")
async def get_suggestions(claims: Annotated[dict, Depends(current_user)], limit: int = Query(default=40, ge=1, le=80)):
    return []


@router.get("/endorsements")
async def get_endorsements(claims: Annotated[dict, Depends(current_user)]):
    return []


@router.post("/accounts/{account_id}/pin")
async def pin_account(account_id: str, claims: Annotated[dict, Depends(current_user)]):
    return Relationship(id=account_id, endorsed=True)


@router.post("/accounts/{account_id}/unpin")
async def unpin_account(account_id: str, claims: Annotated[dict, Depends(current_user)]):
    return Relationship(id=account_id, endorsed=False)


@router.get("/accounts/{account_id}/lists")
async def account_lists(account_id: str, claims: Annotated[dict, Depends(current_user)] = None):
    return []


@router.get("/domain_blocks")
async def get_domain_blocks(claims: Annotated[dict, Depends(current_user)],
                            limit: int = Query(default=100, ge=1, le=200)):
    return []


@router.post("/domain_blocks")
async def add_domain_block(claims: Annotated[dict, Depends(current_user)]):
    return {}


@router.delete("/domain_blocks")
async def remove_domain_block(claims: Annotated[dict, Depends(current_user)]):
    return {}

