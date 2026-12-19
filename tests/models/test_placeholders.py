# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from profed.components.api.http import MastodonJSONResponse
from profed.models.mastodon import Account, placeholder_account, placeholder_avatar, placeholder_header

from _fakes import configured


@pytest.fixture(autouse=True)
def instance():
    with configured({"profed": {"run": ""}, "web_server": {"domain": "profed.example"}}):
        yield


def account(**pictures) -> Account:
    return Account.from_actor(pictures,
                              acct="alice@profed.example",
                              uri="https://profed.example/actors/alice",
                              url="https://profed.example/@alice")


def pictures(shown: dict) -> tuple:
    return shown["avatar"], shown["avatar_static"], shown["header"], shown["header_static"]


def test_the_placeholders_are_static_files_of_the_instance():
    assert (placeholder_avatar(), placeholder_header()) == ("https://profed.example/static/avatar.png",
                                                            "https://profed.example/static/header.png")


def test_an_account_without_pictures_shows_the_placeholders():
    assert pictures(account().model_dump(mode="json")) == (placeholder_avatar(),
                                                           placeholder_avatar(),
                                                           placeholder_header(),
                                                           placeholder_header())


def test_own_pictures_stay():
    shown = account(icon={"url": "https://profed.example/media/a"}, image={"url": "https://profed.example/media/h"})

    assert pictures(shown.model_dump(mode="json")) == ("https://profed.example/media/a",
                                                       "https://profed.example/media/a",
                                                       "https://profed.example/media/h",
                                                       "https://profed.example/media/h")


def test_a_stored_account_keeps_the_gap():
    assert pictures(account().model_dump()) == (None, None, None, None)


def test_an_unknown_actor_shows_the_placeholders_too():
    assert placeholder_account("https://remote.example/users/bob").model_dump(mode="json")["avatar"] == (
        placeholder_avatar())


def test_the_api_answers_with_the_placeholders():
    app = FastAPI()

    @app.get("/account", response_class=MastodonJSONResponse)
    async def shown():
        return account()

    assert pictures(TestClient(app).get("/account").json())[::2] == (placeholder_avatar(), placeholder_header())

