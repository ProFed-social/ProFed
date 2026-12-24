# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import time
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
from fastapi import FastAPI, Request
from starlette.testclient import TestClient

from profed.components.client import auth, errors, pictures


CLIENT_CFG = {"client": {"client_id": "cid",
                         "client_secret": "csecret",
                         "scope": "read write",
                         "session_ttl": 86400,
                         "cookie_secure": True}}


def _app():
    app = FastAPI()
    errors.mount(app)
    app.include_router(auth.router)
    return app


def _response(status=200, json_data=None):
    response = MagicMock()
    response.status_code = status
    response.text = ""
    response.json = MagicMock(return_value=json_data or {})
    response.raise_for_status = MagicMock(return_value=response)
    return response


async def test_current_user_optional_returns_session():
    request = MagicMock()
    request.cookies = {"session": "sid1"}
    kv = MagicMock()
    kv.get = AsyncMock(return_value={"username": "alice", "token": "t"})

    with patch("profed.components.client.auth.key_value_store", return_value=kv):
        assert await auth.current_user_optional(request) == {"username": "alice", "token": "t"}

    assert kv.get.await_args.args[0] == "client:session:sid1"


async def test_current_user_optional_without_cookie_returns_none():
    request = MagicMock()
    request.cookies = {}

    assert await auth.current_user_optional(request) is None


def test_login_redirects_to_authorize_and_sets_state_cookie():
    with patch("profed.components.client.auth.config", new=lambda: CLIENT_CFG), \
         patch("profed.components.client.auth.domain", new=lambda: "example.test"):
        response = TestClient(_app()).get("/login", follow_redirects=False)

    assert response.status_code == 302
    location = response.headers["location"]
    assert location.startswith("/oauth/authorize?")
    assert "client_id=cid" in location
    assert "redirect_uri=https%3A%2F%2Fexample.test%2Fauth%2Fcallback" in location
    assert "profed_identity=person" in location
    assert response.cookies.get("oauth_state") is not None


def test_callback_rejects_state_mismatch():
    client = TestClient(_app())
    client.cookies.set("oauth_state", "other")

    with patch("profed.components.client.auth.config", new=lambda: CLIENT_CFG):
        response = client.get("/auth/callback?code=c&state=s", follow_redirects=False)

    assert response.status_code == 400


def _callback(api, kv):
    client = TestClient(_app())
    client.cookies.set("oauth_state", "s")

    with patch("profed.components.client.auth.config", new=lambda: CLIENT_CFG), \
         patch("profed.components.client.auth.api_client", return_value=api), \
         patch("profed.components.client.auth.key_value_store", return_value=kv):
        return client.get("/auth/callback?code=the-code&state=s", follow_redirects=False)


def _logging_in(history=None):
    api = MagicMock()
    api.post = AsyncMock(return_value=_response(200, {"access_token": "acc-tok"}))
    api.get = AsyncMock(side_effect=[_response(200, {"username": "alice",
                                                     "acct": "alice@example.com",
                                                     "display_name": "Alice",
                                                     "avatar": "https://example.com/alice.png"}),
                                     _response(200, history if history is not None else {"counts": [],
                                                                                         "last_toned": None})])
    return api


def test_callback_exchanges_token_and_creates_session():
    api = _logging_in()
    kv = MagicMock()
    kv.set = AsyncMock()

    response = _callback(api, kv)

    assert response.status_code == 303
    assert api.post.await_args.args[0] == "/oauth/token"
    assert api.post.await_args.kwargs["data"]["code"] == "the-code"
    assert api.get.await_args_list[0].kwargs["token"] == "acc-tok"
    assert kv.set.await_args.args[0].startswith("client:session:")
    assert kv.set.await_args.args[1] == {"username": "alice",
                                         "acct": "alice@example.com",
                                         "display_name": "Alice",
                                         "avatar": "https://example.com/alice.png",
                                         "token": "acc-tok",
                                         "posting": {"visibility": "public", "language": ""},
                                         "reactions": {},
                                         "tone": ""}
    assert response.cookies.get("session") is not None


def test_a_new_session_carries_the_reaction_history():
    api = _logging_in({"counts": [{"emoji": "\U0001F44D", "n_of_uses": 2},
                                  {"emoji": "\U0001F44D\U0001F3FD", "n_of_uses": 3},
                                  {"emoji": "\U0001F389", "n_of_uses": 1}],
                       "last_toned": "\U0001F44D\U0001F3FD"})
    kv = MagicMock()
    kv.set = AsyncMock()

    _callback(api, kv)

    assert api.get.await_args_list[1].args[0] == "/api/profed/reactions/history"
    assert kv.set.await_args.args[1]["reactions"] == {"\U0001F44D": 5, "\U0001F389": 1}
    assert kv.set.await_args.args[1]["tone"] == "medium"


def test_a_failing_reaction_history_does_not_stop_the_login():
    unavailable = _response(503)
    unavailable.json = MagicMock(side_effect=ValueError("no json"))
    api = _logging_in()
    api.get = AsyncMock(side_effect=[_response(200, {"username": "alice", "acct": "alice@example.com"}), unavailable])
    kv = MagicMock()
    kv.set = AsyncMock()

    assert _callback(api, kv).status_code == 303
    assert kv.set.await_args.args[1]["reactions"] == {}
    assert kv.set.await_args.args[1]["tone"] == ""


def test_a_user_without_account_gets_a_session_for_the_editor():
    api = _logging_in()
    api.get = AsyncMock(side_effect=[_response(404, {"error": "account_not_found"})])
    kv = MagicMock()
    kv.set = AsyncMock()

    response = _callback(api, kv)

    assert response.status_code == 303
    assert response.headers["location"] == "/profile/edit"
    assert kv.set.await_args.args[1] == {"token": "acc-tok",
                                         "profile_pending": True,
                                         "posting": {"visibility": "public", "language": ""},
                                         "reactions": {},
                                         "tone": ""}
    assert api.get.await_count == 1


def test_callback_fails_when_token_exchange_fails():
    api = MagicMock()
    api.post = AsyncMock(return_value=_response(401, {}))
    kv = MagicMock()
    kv.set = AsyncMock()

    client = TestClient(_app())
    client.cookies.set("oauth_state", "s")

    with patch("profed.components.client.auth.config", new=lambda: CLIENT_CFG), \
         patch("profed.components.client.auth.api_client", return_value=api), \
         patch("profed.components.client.auth.key_value_store", return_value=kv):
        response = client.get("/auth/callback?code=c&state=s", follow_redirects=False)

    assert response.status_code == 502
    kv.set.assert_not_awaited()


def logged_out(session):
    kv = MagicMock()
    kv.get = AsyncMock(return_value=session)
    kv.delete = AsyncMock()
    api = MagicMock()
    api.post = AsyncMock(return_value=_response(200, {}))
    client = TestClient(_app())
    client.cookies.set("session", "sid1")

    with patch("profed.components.client.auth.key_value_store", return_value=kv), \
         patch("profed.components.client.auth.api_client", return_value=api):
        return client.get("/logout", follow_redirects=False), kv, api


def test_logout_deletes_session_and_clears_cookie():
    response, kv, api = logged_out({"username": "alice", "token": "t-alice"})

    assert response.status_code == 303
    assert kv.delete.await_args.args[0] == "client:session:sid1"


def test_logout_revokes_the_token():
    response, kv, api = logged_out({"username": "alice", "token": "t-alice"})

    api.post.assert_awaited_once_with("/oauth/revoke", data={"token": "t-alice"})


def test_logout_while_acting_revokes_the_token_of_the_person():
    response, kv, api = logged_out({"username": "amce_",
                                    "token": "t-amce",
                                    "acting": "o1",
                                    "person": {"username": "alice", "acct": "alice", "token": "t-alice"}})

    api.post.assert_awaited_once_with("/oauth/revoke", data={"token": "t-alice"})


def test_logout_without_session_revokes_nothing():
    response, kv, api = logged_out(None)

    assert response.status_code == 303
    api.post.assert_not_awaited()


def test_safe_next_accepts_local_paths():
    assert auth.safe_next("/settings") == "/settings"
    assert auth.safe_next("/@alice/sub/path") == "/@alice/sub/path"


def test_safe_next_rejects_offsite_and_loop_targets():
    assert auth.safe_next(None) == "/"
    assert auth.safe_next("") == "/"
    assert auth.safe_next("//evil.example") == "/"
    assert auth.safe_next("/\\evil.example") == "/"
    assert auth.safe_next("https://evil.example") == "/"
    assert auth.safe_next("/login") == "/"
    assert auth.safe_next("/login?next=/x") == "/"


def test_login_carries_validated_next_in_return_cookie():
    with patch("profed.components.client.auth.config", new=lambda: CLIENT_CFG), \
         patch("profed.components.client.auth.domain", new=lambda: "example.test"):
        response = TestClient(_app()).get("/login?next=/settings", follow_redirects=False)

    assert response.status_code == 302
    assert str(response.cookies.get("oauth_return")).strip('"') == "/settings"


def test_login_ignores_offsite_next():
    with patch("profed.components.client.auth.config", new=lambda: CLIENT_CFG), \
         patch("profed.components.client.auth.domain", new=lambda: "example.test"):
        response = TestClient(_app()).get("/login?next=//evil.example", follow_redirects=False)

    assert response.cookies.get("oauth_return") is None


def _callback_client(return_target):
    api = MagicMock()
    api.post = AsyncMock(return_value=_response(200, {"access_token": "acc-tok"}))
    api.get = AsyncMock(return_value=_response(200, {"username": "alice", "acct": "alice@example.com"}))
    kv = MagicMock()
    kv.set = AsyncMock()

    client = TestClient(_app())
    client.cookies.set("oauth_state", "s")
    client.cookies.set("oauth_return", return_target)
    return client, api, kv


def test_callback_redirects_to_return_target():
    client, api, kv = _callback_client("/settings")

    with patch("profed.components.client.auth.config", new=lambda: CLIENT_CFG), \
         patch("profed.components.client.auth.api_client", return_value=api), \
         patch("profed.components.client.auth.key_value_store", return_value=kv):
        response = client.get("/auth/callback?code=c&state=s", follow_redirects=False)

    assert response.status_code == 303
    assert response.headers["location"] == "/settings"


def test_callback_rejects_tampered_return_target():
    client, api, kv = _callback_client("//evil.example")

    with patch("profed.components.client.auth.config", new=lambda: CLIENT_CFG), \
         patch("profed.components.client.auth.api_client", return_value=api), \
         patch("profed.components.client.auth.key_value_store", return_value=kv):
        response = client.get("/auth/callback?code=c&state=s", follow_redirects=False)

    assert response.status_code == 303
    assert response.headers["location"] == "/"


def _protected_app():
    app = FastAPI()

    @app.get("/secret")
    @auth.requires_login
    async def secret(request: Request, session):
        return session["username"]

    @app.post("/secret")
    @auth.requires_login
    async def secret_post(request: Request, session):
        return "ok"

    return app


def _guard(session):
    async def _user(request):
        return session

    return _user


def test_requires_login_redirects_get_to_login_with_encoded_next():
    with patch("profed.components.client.auth.current_user_optional", _guard(None)):
        response = TestClient(_protected_app()).get("/secret?tab=x", follow_redirects=False)

    assert response.status_code == 303
    assert response.headers["location"] == "/login?next=%2Fsecret%3Ftab%3Dx"


def test_requires_login_returns_401_hx_redirect_for_non_get():
    with patch("profed.components.client.auth.current_user_optional", _guard(None)):
        response = TestClient(_protected_app()).post("/secret", follow_redirects=False)

    assert response.status_code == 401
    assert response.headers["HX-Redirect"] == "/login?next=%2Fsecret"


def test_requires_login_passes_session_to_handler():
    with patch("profed.components.client.auth.current_user_optional", _guard({"username": "alice", "token": "t"})):
        response = TestClient(_protected_app()).get("/secret", follow_redirects=False)

    assert response.status_code == 200
    assert response.json() == "alice"


def test_requires_login_sends_a_pending_profile_to_the_editor():
    with patch("profed.components.client.auth.current_user_optional", _guard({"token": "t", "profile_pending": True})):
        response = TestClient(_protected_app()).get("/secret", follow_redirects=False)

    assert response.status_code == 303
    assert response.headers["location"] == "/profile/edit"


def test_requires_login_sends_a_pending_profile_htmx_request_to_the_editor():
    with patch("profed.components.client.auth.current_user_optional", _guard({"token": "t", "profile_pending": True})):
        response = TestClient(_protected_app()).post("/secret", follow_redirects=False)

    assert response.status_code == 403
    assert response.headers["HX-Redirect"] == "/profile/edit"


def test_requires_session_lets_a_pending_profile_through():
    app = FastAPI()

    @app.get("/editor")
    @auth.requires_session
    async def editor(request: Request, session):
        return session["token"]

    with patch("profed.components.client.auth.current_user_optional", _guard({"token": "t", "profile_pending": True})):
        response = TestClient(app).get("/editor", follow_redirects=False)

    assert response.json() == "t"


def test_requires_session_still_needs_a_login():
    app = FastAPI()

    @app.get("/editor")
    @auth.requires_session
    async def editor(request: Request, session):
        return session["token"]

    with patch("profed.components.client.auth.current_user_optional", _guard(None)):
        response = TestClient(app).get("/editor", follow_redirects=False)

    assert response.headers["location"] == "/login?next=%2Feditor"


async def test_page_context_reports_a_pending_profile():
    request = MagicMock()
    request.cookies = {"session": "sid1"}
    request.url.path = "/profile/edit"
    request.url.query = ""
    kv = MagicMock()
    kv.get = AsyncMock(return_value={"token": "t", "profile_pending": True})

    with patch("profed.components.client.auth.key_value_store", return_value=kv):
        ctx = await auth.page_context(request)

    assert (ctx["current_username"], ctx["signed_in"], ctx["profile_pending"]) == (None, True, True)


async def test_page_context_anonymous_carries_login_url_with_current_path():
    request = MagicMock()
    request.cookies = {}
    request.url.path = "/@christof"
    request.url.query = ""

    ctx = await auth.page_context(request)

    assert ctx["current_username"] is None
    assert ctx["login_url"] == "/login?next=%2F%40christof"


async def test_page_context_tells_whom_the_session_acts_for():
    request = MagicMock()
    request.cookies = {"session": "sid1"}
    request.url.path = "/"
    request.url.query = ""
    kv = MagicMock()
    kv.get = AsyncMock(return_value={"username": "amce_",
                                     "display_name": "AMCE",
                                     "avatar": "https://example.com/amce.png",
                                     "token": "t-amce",
                                     "acting": "o1",
                                     "checked": time.time()})

    with patch("profed.components.client.auth.key_value_store", return_value=kv):
        ctx = await auth.page_context(request)

    assert ((ctx["current_display_name"], ctx["current_avatar"], ctx["acting"]) ==
            ("AMCE", "https://example.com/amce.png", "o1"))


async def test_page_context_names_an_older_session_by_its_username():
    request = MagicMock()
    request.cookies = {"session": "sid1"}
    request.url.path = "/"
    request.url.query = ""
    kv = MagicMock()
    kv.get = AsyncMock(return_value={"username": "christof", "token": "t"})

    with patch("profed.components.client.auth.key_value_store", return_value=kv):
        ctx = await auth.page_context(request)

    assert (ctx["current_display_name"], ctx["current_avatar"], ctx["acting"]) == ("christof", None, None)


def waiting_for_its_avatar():
    return pictures.after_creating({"username": "alice", "token": "t", "avatar": "https://example.com/m1"},
                                   {"avatar": "https://example.com/m1"})


def acting_for(**changes):
    return {"username": "amce_",
            "acct": "amce_@example.com",
            "display_name": "AMCE",
            "avatar": "https://example.com/amce",
            "token": "t",
            "acting": "4f2a_",
            **changes}


async def account_of(session, status_code=200, **account):
    kv = MagicMock(set=AsyncMock())
    api = MagicMock(get=AsyncMock(return_value=httpx.Response(status_code,
                                                              json={"username": "acme_",
                                                                    "acct": "acme_@example.com",
                                                                    "avatar": "https://example.com/amce",
                                                                    **account})))
    request = MagicMock(cookies={"session": "sid1"})

    with (patch("profed.components.client.auth.key_value_store", return_value=kv),
          patch("profed.components.client.auth.api_client", return_value=api),
          patch("profed.components.client.auth.config", return_value={"client": {"session_ttl": 60}})):
        return await auth.with_current_account(request, session), [call.args[1] for call in kv.set.await_args_list]


async def test_a_session_for_an_organization_learns_its_new_handle():
    before = time.time()
    session, saved = await account_of(acting_for())

    assert {key: value for key, value in session.items() if key != "checked"} == acting_for(username="acme_",
                                                                                            acct="acme_@example.com")
    assert before <= session["checked"] <= time.time()
    assert saved == [session]


@pytest.mark.parametrize("name, shown", [("AMCE", "AMCE"), ("amce_", "acme_"), (None, "acme_")])
async def test_an_organization_without_a_name_goes_by_its_new_handle(name, shown):
    session, _ = await account_of(acting_for(display_name=name))

    assert session["display_name"] == shown


@pytest.mark.parametrize("ago, asked", [(50, False), (70, True)])
async def test_the_handle_is_asked_for_once_a_minute(ago, asked):
    session, saved = await account_of(acting_for(checked=time.time() - ago))

    assert (session["username"], len(saved)) == (("acme_", 1) if asked else ("amce_", 0))


async def test_a_person_keeps_its_name_without_asking():
    session = {"username": "alice", "token": "t"}

    assert await account_of(session) == (session, [])


async def test_an_unanswered_question_changes_nothing():
    assert await account_of(acting_for(), 503) == (acting_for(), [])


async def test_a_scaled_avatar_arrives_with_the_new_handle():
    waiting = pictures.after_creating(acting_for(avatar="https://example.com/m1"), {"avatar": "https://example.com/m1"})

    session, saved = await account_of(waiting, avatar="https://example.com/m1_large")

    assert (session["username"], session["avatar"]) == ("acme_", "https://example.com/m1_large")
    assert saved == [session] and not pictures.is_scaling(session)


async def test_only_the_avatar_of_a_person_changes():
    waiting = pictures.after_creating({"username": "alice", "token": "t", "avatar": "https://example.com/m1"},
                                      {"avatar": "https://example.com/m1"})

    session, _ = await account_of(waiting, avatar="https://example.com/m1_large")

    assert (session["username"], session["avatar"]) == ("alice", "https://example.com/m1_large")


async def context_of(session, status_code, avatar):
    request = MagicMock()
    request.cookies = {"session": "sid1"}
    request.url.path = "/"
    request.url.query = ""
    kv = MagicMock(set=AsyncMock())
    api = MagicMock(get=AsyncMock(return_value=httpx.Response(status_code, json={"avatar": avatar})))

    with (patch("profed.components.client.auth.key_value_store", return_value=kv),
          patch("profed.components.client.auth.api_client", return_value=api),
          patch("profed.components.client.auth.config", return_value={"client": {"session_ttl": 60}})):
        return ((await auth.page_context(request, session))["current_avatar"],
                kv.set.await_args_list,
                api.get.await_count)


async def test_page_context_takes_the_scaled_avatar_once_it_is_there():
    avatar, saved, asked = await context_of(waiting_for_its_avatar(), 200, "https://example.com/m1_large")

    assert (avatar, asked) == ("https://example.com/m1_large", 1)
    assert [call.args[1]["avatar"] for call in saved] == ["https://example.com/m1_large"]
    assert not pictures.is_scaling(saved[0].args[1])


@pytest.mark.parametrize("status_code, stated", [(200, "https://example.com/m1"),
                                                 (503, "https://example.com/m1_large")])
async def test_page_context_keeps_the_original_until_then(status_code, stated):
    assert await context_of(waiting_for_its_avatar(), status_code, stated) == ("https://example.com/m1", [], 1)


async def test_page_context_does_not_ask_without_a_reason():
    assert await context_of({"username": "alice", "token": "t", "avatar": "a"}, 200, "b") == ("a", [], 0)


async def test_page_context_reports_logged_in_username():
    request = MagicMock()
    request.cookies = {"session": "sid1"}
    request.url.path = "/@christof"
    request.url.query = ""
    kv = MagicMock()
    kv.get = AsyncMock(return_value={"username": "christof", "token": "t"})

    with patch("profed.components.client.auth.key_value_store", return_value=kv):
        ctx = await auth.page_context(request)

    assert ctx["current_username"] == "christof"


async def test_save_session_writes_the_session_back_under_its_own_key():
    request = MagicMock()
    request.cookies = {"session": "sid1"}
    kv = MagicMock()
    kv.set = AsyncMock()

    with patch("profed.components.client.auth.config", new=lambda: CLIENT_CFG), \
         patch("profed.components.client.auth.key_value_store", return_value=kv):
        await auth.save_session(request, {"username": "alice", "tone": "medium"})

    assert kv.set.await_args.args == ("client:session:sid1", {"username": "alice", "tone": "medium"}, 86400)


async def test_save_session_without_a_cookie_writes_nothing():
    request = MagicMock()
    request.cookies = {}
    kv = MagicMock()
    kv.set = AsyncMock()

    with patch("profed.components.client.auth.key_value_store", return_value=kv):
        await auth.save_session(request, {"username": "alice"})

    kv.set.assert_not_awaited()


def test_the_posting_defaults_of_the_account_land_in_the_session():
    api = _logging_in()
    api.get = AsyncMock(side_effect=[_response(200, {"username": "alice",
                                                     "acct": "alice@example.com",
                                                     "source": {"privacy": "unlisted", "language": "de"}}),
                                     _response(200, {"counts": [], "last_toned": None})])
    kv = MagicMock()
    kv.set = AsyncMock()

    _callback(api, kv)

    assert kv.set.await_args.args[1]["posting"] == {"visibility": "unlisted", "language": "de"}


def test_an_account_without_posting_defaults_falls_back_to_public():
    api = _logging_in()
    kv = MagicMock()
    kv.set = AsyncMock()

    _callback(api, kv)

    assert kv.set.await_args.args[1]["posting"] == {"visibility": "public", "language": ""}

