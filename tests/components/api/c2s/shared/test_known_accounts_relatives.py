# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import re
from datetime import datetime, timezone
from typing import Optional
from unittest.mock import AsyncMock, MagicMock

import pytest

import profed.components.api.c2s.shared.known_accounts.storage as storage_module
from profed.components.api.c2s.shared.known_accounts.service import lookup_by_actor_url, with_relatives
from profed.models.mastodon import Account
from profed.models.organization_facts import OrganizationFacts

from _fakes import configured


def actor(name: str, host: str = "remote.example") -> str:
    return f"https://{host}/actors/{name}"


def organization(name: str, host: str = "remote.example", parent=None, children=(), **more) -> dict:
    return Account.from_actor({"type": "Organization",
                               "name": name.title(),
                               "slogan": f"{name} slogan",
                               **({"parentOrganization": parent} if parent else {}),
                               **({"subOrganization": list(children)} if children else {}),
                               **more},
                              acct=f"{name}@{host}",
                              uri=actor(name, host),
                              url=f"https://{host}/@{name}").model_dump()


def row(account: dict) -> dict:
    return {"account_id": int(account["id"]),
            "acct": account["acct"],
            "actor_url": account["uri"],
            "account": account,
            "last_webfinger_at": datetime.now(timezone.utc)}


class KnownAccounts:
    def __init__(self, *accounts):
        self.rows = {account["uri"]: row(account) for account in accounts}
        self.asked: list[list[str]] = []

    async def get_by_actor_url(self, actor_url):
        return self.rows.get(actor_url)

    async def get_by_actor_urls(self, actor_urls):
        self.asked.append(list(actor_urls))
        return [{"actor_url": url, "account": self.rows[url]["account"]} for url in actor_urls if url in self.rows]


@pytest.fixture(autouse=True)
def instance():
    with configured({"profed": {"run": ""}, "web_server": {"domain": "profed.example"}}):
        yield


@pytest.fixture
def known(monkeypatch):
    def holding(*accounts):
        fake = KnownAccounts(*accounts)
        monkeypatch.setattr(storage_module, "_instance", fake)
        return fake

    return holding


def stored(fake: KnownAccounts, name: str, host: str = "remote.example") -> Account:
    return Account.model_validate(fake.rows[actor(name, host)]["account"])


def organization_of(account: Optional[Account]) -> OrganizationFacts:
    assert account is not None and account.organization is not None
    return account.organization


def requested(fake_bus) -> list[tuple[str, str]]:
    return [(event["event_type"], event["object_id"]) for event in fake_bus.topic("unknown_actors").published]


def family():
    return (organization("acme", children=[actor("press"), {"id": actor("dev")}]),
            organization("press", parent=actor("acme")),
            organization("dev", parent={"id": actor("acme")}))


async def test_accounts_never_show_relatives_on_their_own(fake_bus, known):
    known(*family())

    organization = organization_of(await lookup_by_actor_url(actor("press")))

    assert organization.slogan == "press slogan"
    assert (organization.parent, organization.children) == (None, [])


async def test_a_parent_that_names_the_child_is_shown_with_its_face(fake_bus, known):
    fake = known(*family())

    shown = organization_of(await with_relatives(stored(fake, "press"))).model_dump()["parent"]

    assert shown == {"uri": actor("acme"),
                     "id": stored(fake, "acme").id,
                     "acct": "acme@remote.example",
                     "username": "acme",
                     "display_name": "Acme",
                     "avatar": None,
                     "url": "https://remote.example/@acme"}


async def test_children_that_name_the_parent_are_shown_in_its_order(fake_bus, known):
    fake = known(*family())

    shown = organization_of(await with_relatives(stored(fake, "acme"))).children

    assert [child.acct for child in shown] == ["press@remote.example", "dev@remote.example"]


async def test_a_claim_of_one_side_only_is_not_shown(fake_bus, known):
    fake = known(organization("acme", children=[actor("press")]),
                 organization("press", parent=actor("acme")),
                 organization("lone", parent=actor("acme")))

    assert organization_of(await with_relatives(stored(fake, "lone"))).parent is None
    assert [child.acct for child in organization_of(await with_relatives(stored(fake, "acme"))).children] == [
        "press@remote.example"]


async def test_a_child_naming_another_parent_is_not_shown(fake_bus, known):
    fake = known(organization("acme", children=[actor("press")]), organization("press", parent=actor("other")))

    assert organization_of(await with_relatives(stored(fake, "acme"))).children == []


async def test_relatives_on_another_host_are_never_shown(fake_bus, known):
    fake = known(organization("acme", children=[actor("press", "evil.example")]),
                 organization("press", "evil.example", parent=actor("acme")))

    assert organization_of(await with_relatives(stored(fake, "acme"))).children == []
    assert organization_of(await with_relatives(stored(fake, "press", "evil.example"))).parent is None


async def test_unknown_relatives_on_the_same_host_are_asked_for(fake_bus, known):
    fake = known(organization("acme", parent=actor("holding"), children=[actor("press"), actor("far", "evil.example")]))

    await with_relatives(stored(fake, "acme"))

    assert requested(fake_bus) == [("discovered_url", actor("holding")), ("discovered_url", actor("press"))]


async def test_local_relatives_are_never_asked_for(fake_bus, known):
    fake = known(organization("acme", "profed.example", children=[actor("press", "profed.example")]))

    await with_relatives(stored(fake, "acme", "profed.example"))

    assert requested(fake_bus) == []


async def test_relatives_are_read_in_one_go(fake_bus, known):
    fake = known(*family())

    await with_relatives(stored(fake, "acme"))

    assert fake.asked == [[actor("press"), actor("dev")]]


async def test_an_organization_without_relatives_reads_nothing_more(fake_bus, known):
    fake = known(organization("solo"))

    assert organization_of(await with_relatives(stored(fake, "solo"))).children == []
    assert fake.asked == []


async def test_a_person_is_left_as_it_is(fake_bus, known):
    fake = known()
    person = Account.from_actor({"type": "Person", "name": "Alice"}, acct="alice@x.example", uri="u", url="u")

    assert await with_relatives(person) is person
    assert fake.asked == []


def flat(sql: str) -> str:
    return re.sub(r"\s+", " ", sql).strip()


async def test_several_accounts_are_read_by_their_actor_urls(monkeypatch):
    connection = MagicMock()
    connection.fetch = AsyncMock(return_value=[{"actor_url": "a", "account": {}}])
    pool = MagicMock()
    pool.acquire = MagicMock(return_value=MagicMock(__aenter__=AsyncMock(return_value=connection),
                                                    __aexit__=AsyncMock(return_value=False)))
    store = storage_module._Storage(pool)

    assert await store.get_by_actor_urls(["a", "b"]) == [{"actor_url": "a", "account": {}}]
    assert flat(connection.fetch.await_args.args[0]) == ("SELECT actor_url, account FROM api.known_accounts "
                                                         "WHERE actor_url = ANY($1::text[])")
    assert connection.fetch.await_args.args[1:] == (["a", "b"],)

