# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from unittest.mock import AsyncMock, patch

import pytest

from profed.components.api.c2s.shared.known_accounts.service import with_software
from profed.models.mastodon import Account


def field(name: str, value: str) -> dict:
    return {"name": name, "value": value, "verified_at": None}


def account(*fields: dict) -> Account:
    return Account(id="1",
                   username="alice",
                   acct="alice@remote.example",
                   display_name="Alice",
                   url="https://remote.example/@alice",
                   uri="https://remote.example/actors/alice",
                   fields=list(fields))


def answering(known: dict):
    return patch("profed.components.api.c2s.shared.known_accounts.service.software_of",
                 new=AsyncMock(side_effect=lambda hosts: {host: known[host] for host in hosts if host in known}))


@pytest.mark.asyncio
async def test_a_field_on_known_software_names_it():
    with answering({"git.acme.example": "forgejo"}):
        shown = await with_software(account(field("Code", "https://git.acme.example/alice")))

    assert shown.fields == [{**field("Code", "https://git.acme.example/alice"), "software": "forgejo"}]


@pytest.mark.asyncio
async def test_a_fediverse_handle_names_the_software_of_its_host():
    with answering({"social.example": "mastodon"}):
        shown = await with_software(account(field("Elsewhere", "@alice@social.example")))

    assert shown.fields[0]["software"] == "mastodon"


@pytest.mark.asyncio
async def test_a_host_without_known_software_adds_nothing():
    with answering({"blog.example": None}):
        shown = await with_software(account(field("Blog", "https://blog.example")))

    assert shown.fields == [field("Blog", "https://blog.example")]


@pytest.mark.asyncio
async def test_only_hosts_without_a_fixed_logo_are_asked_once_each():
    with answering({}) as asked:
        await with_software(account(field("Code", "https://github.com/alice"),
                                    field("Mail", "alice@acme.example"),
                                    field("Blog", "https://blog.example/a"),
                                    field("Notes", "https://blog.example/b"),
                                    field("Elsewhere", "@alice@social.example")))

    assert asked.await_args_list[0].args == (["blog.example", "social.example"],)


@pytest.mark.asyncio
async def test_the_other_fields_stay_as_they_are():
    with answering({"git.acme.example": "forgejo"}):
        shown = await with_software(account(field("Location", "Zürich"), field("Code", "https://git.acme.example")))

    assert shown.fields[0] == field("Location", "Zürich")

