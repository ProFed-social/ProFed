# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import asyncio
import json
from datetime import datetime, timezone, timedelta
from typing import Optional

from profed.components.api.c2s.shared.known_servers.service import software_of
from profed.components.api.c2s.shared.organizations import names
from profed.contacts import classified
from profed.core.message_bus import message_bus
from profed.handles import is_organization_handle
from profed.identity import actor_url_from_username, is_local, is_local_url, username_from_acct
from profed.logos import wanted_host
from profed.models.activity_pub.attribution import origin
from profed.models.mastodon import Account
from profed.models.organization_facts import OrganizationFacts, Related
from profed.topics.unknown_actors_topic import throttled_id

from .storage import storage


WEBFINGER_CACHE_TTL = 86400


async def request_resolution(event_type: str, name: str) -> None:
    async with message_bus().topic("unknown_actors").publish() as publish:
        await publish(event_type=event_type,
                      object_id=name,
                      payload={},
                      message_id=throttled_id("known_accounts", name))


async def _request_acct(acct: str) -> None:
    if not is_local(acct):
        await request_resolution("discovered_acct", acct)


async def _request_actor_url(actor_url: str) -> None:
    if not is_local_url(actor_url):
        await request_resolution("discovered_url", actor_url)


async def _request_if(test, result, callback, *args, **kwargs):
    if test:
        await callback(*args, **kwargs)
    return result


async def _request_if_none(result, callback, *args, **kwargs):
    return await _request_if(result is None, result, callback, *args, **kwargs)


def _is_fresh(row: dict, ttl: int) -> bool:
    if is_local(row.get("acct") or ""):
        return True

    last = row["last_webfinger_at"]
    if isinstance(last, str):
        last = datetime.fromisoformat(last)
    if last.tzinfo is None:
        last = last.replace(tzinfo=timezone.utc)

    return datetime.now(timezone.utc) - last < timedelta(seconds=ttl)


def _ttl(config: dict | None) -> int:
    return int(((config or {}).get("webfinger_cache_ttl", WEBFINGER_CACHE_TTL)
                if config is not None else
                WEBFINGER_CACHE_TTL))


async def _refreshed(row: dict, config: dict | None) -> dict:
    return await _request_if(not _is_fresh(row, _ttl(config)), row, _request_actor_url, row["actor_url"])


def _verified_at(entry: dict) -> str | None:
    return entry.get("checked_at") if entry.get("state") == "verified" else None


def _with_state(field: dict, entry: dict) -> dict:
    return dict(field, verified_at=_verified_at(entry), **({"state": entry["state"]} if entry.get("state") else {}))


def _verified_fields(fields: list, links: dict) -> list:
    return [_with_state(field, links.get(field.get("value")) or {}) for field in fields]


def _me_links(row: dict) -> dict:
    known = row.get("me_links") or {}
    return json.loads(known) if isinstance(known, str) else known


def without_relatives(account: Account) -> Account:
    return (account.model_copy(update={"organization": account.organization.model_copy(update={"parent": None,
                                                                                               "children": []})})
            if account.organization is not None else
            account)


def _account_from_row(row: dict) -> Account:
    def verified(account: Account) -> Account:
        return account.model_copy(update={"fields": _verified_fields(account.fields, _me_links(row))})

    return without_relatives(verified(Account.model_validate(row["account"])))


async def lookup_by_id(account_id: int, config: dict | None = None) -> Optional[Account]:
    row = await (await storage()).get_by_id(account_id)
    return _account_from_row(await _refreshed(row, config)) if row is not None else None


async def holder_of(acct: str) -> Optional[dict]:
    async def held_by(organization: Optional[str]) -> Optional[dict]:
        return (await (await storage()).get_by_actor_url(actor_url_from_username(organization))
                if organization is not None else
                None)

    async def looked_up(handle: str) -> Optional[dict]:
        return (await held_by(await (await names.storage()).holder(handle))
                if is_local(acct) and is_organization_handle(handle) else
                None)

    return await looked_up(username_from_acct(acct))


async def lookup_by_acct(acct: str, config: dict | None = None) -> Optional[Account]:
    row = await _request_if_none(await (await storage()).get_by_acct(acct) or await holder_of(acct),
                                 _request_acct,
                                 acct)
    return _account_from_row(await _refreshed(row, config)) if row is not None else None


async def lookup_by_actor_url(actor_url: str, config: dict | None = None) -> Optional[Account]:
    row = await _request_if_none(await (await storage()).get_by_actor_url(actor_url), _request_actor_url, actor_url)
    return _account_from_row(await _refreshed(row, config)) if row is not None else None


async def lookup_multiple(actor_urls: list[str], config: dict | None = None) -> dict[str, Account]:
    return {u: a
            for u, a in zip(actor_urls, await asyncio.gather(*(lookup_by_actor_url(u, config) for u in actor_urls)))
            if a is not None}


async def cached_by_actor_url(actor_url: str) -> Optional[Account]:
    row = await (await storage()).get_by_actor_url(actor_url)
    return _account_from_row(row) if row is not None else None


async def cached_multiple(actor_urls: list[str]) -> dict[str, Account]:
    return {url: account
            for url, account in zip(actor_urls, await asyncio.gather(*(cached_by_actor_url(url) for url in actor_urls)))
            if account is not None}


def declared(row: Optional[dict]) -> OrganizationFacts:
    def facts(stated: Optional[dict]) -> OrganizationFacts:
        return OrganizationFacts.model_validate(stated) if stated else OrganizationFacts()

    return facts(((row or {}).get("account") or {}).get("organization"))


def neighbours(one: str, other: str) -> bool:
    return origin(one) == origin(other)


def face(row: dict) -> Related:
    def of(account: Account) -> Related:
        return Related(uri=row["actor_url"],
                       id=account.id,
                       acct=account.acct,
                       username=account.username,
                       display_name=account.display_name,
                       avatar=account.avatar,
                       url=account.url)

    return of(Account.model_validate(row["account"]))


async def with_software(account: Account) -> Account:
    def wanted(field: dict) -> Optional[str]:
        return wanted_host(classified(field.get("name") or "", field.get("value") or ""))

    def marked(field: dict, known: dict[str, Optional[str]]) -> dict:
        return {**field, "software": known[wanted(field) or ""]} if known.get(wanted(field) or "") else field

    async def answered(known: dict[str, Optional[str]]) -> Account:
        return account.model_copy(update={"fields": [marked(field, known) for field in account.fields]})

    return await answered(await software_of(sorted({host for host in map(wanted, account.fields) if host})))


async def with_successor(account: Account) -> Account:
    def stated(row: Optional[dict], key: str):
        return ((row or {}).get("account") or {}).get(key)

    def succeeded(row: Optional[dict]) -> Account:
        return (account.model_copy(update={"moved": _account_from_row(row)})
                if row is not None and account.uri in (stated(row, "also_known_as") or []) else
                account)

    async def looked_up(successor: Optional[str]) -> Account:
        return (succeeded(await _request_if_none(await (await storage()).get_by_actor_url(successor),
                                                 _request_actor_url,
                                                 successor))
                if successor is not None else
                account)

    return await looked_up(stated(await (await storage()).get_by_actor_url(account.uri), "moved_to"))


async def with_relatives(account: Account) -> Account:
    def wanted(own: OrganizationFacts) -> list[str]:
        return [uri
                for uri in [*([own.parent.uri] if own.parent else []), *(child.uri for child in own.children)]
                if neighbours(account.uri, uri)]

    def parent_of(own: OrganizationFacts, rows: dict[str, dict]) -> Optional[Related]:
        row = rows.get(own.parent.uri) if own.parent else None
        return (face(row)
                if row is not None and account.uri in [child.uri for child in declared(row).children] else
                None)

    def children_of(own: OrganizationFacts, rows: dict[str, dict]) -> list[Related]:
        return [face(rows[child.uri])
                for child in own.children
                if child.uri in rows and (declared(rows[child.uri]).parent or Related(uri="")).uri == account.uri]

    async def answered(own: OrganizationFacts, rows: dict[str, dict]) -> Account:
        await asyncio.gather(*(_request_actor_url(uri) for uri in wanted(own) if uri not in rows))
        return account.model_copy(update={"organization": (account.organization or OrganizationFacts()).model_copy(
            update={"parent": parent_of(own, rows), "children": children_of(own, rows)})})

    async def looked_up(own: OrganizationFacts) -> Account:
        found = await (await storage()).get_by_actor_urls(wanted(own)) if wanted(own) else []
        return await answered(own, {row["actor_url"]: row for row in found})

    return (await looked_up(declared(await (await storage()).get_by_actor_url(account.uri)))
            if account.organization is not None else
            account)

