# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.routing import Match

from profed.components.api.c2s import profed
from profed.components.api.c2s.oauth import projection as oauth_projection
from profed.components.api.c2s.profed.organizations import router as organizations_module
from profed.components.api.c2s.shared.actors import storage as actors_storage
from profed.components.api.c2s.shared.auth import current_token, current_user
from profed.components.api.c2s.shared.organizations import names as organizations_names
from profed.components.api.c2s.shared.organizations import storage as organizations_storage
from profed.components.api.config import cfg
from profed.handles import is_marked_as_organization
from profed.models.mastodon import placeholder_avatar
from profed.topics.organizations_topic import naming

from _fakes import FakeOrganizationNames, FakeOrganizations, organization_row


def amce():
    return FakeOrganizations([organization_row()])


def press():
    return organization_row("o2", "press.amce_", None, "o1", name="AMCE Press")


def as_claims(monkeypatch, claims, store, users=("alice", "bob", "carol"), token=None, accounts=None, names=None):
    async def known_user(name):
        return name in users

    async def fetch(username):
        return (accounts or {}).get(username)

    monkeypatch.setattr(organizations_storage, "storage", AsyncMock(return_value=store))
    monkeypatch.setattr(organizations_names, "storage", AsyncMock(return_value=FakeOrganizationNames(names)))
    monkeypatch.setitem(cfg, "organization_name_lock_days", 365.0)
    monkeypatch.setattr(actors_storage, "storage", AsyncMock(return_value=SimpleNamespace(fetch=fetch)))
    monkeypatch.setattr(organizations_module, "known_user", known_user)
    app = FastAPI()
    app.include_router(organizations_module.router)
    app.dependency_overrides[current_user] = lambda: claims
    app.dependency_overrides[current_token] = lambda: token or {"token": "t-other",
                                                                "username": claims["preferred_username"],
                                                                "client_id": "app"}
    return TestClient(app)


def as_user(monkeypatch, username, store, users=("alice", "bob", "carol"), accounts=None, names=None):
    return as_claims(monkeypatch,
                     {"preferred_username": username, "sub": username},
                     store,
                     users,
                     accounts=accounts,
                     names=names)


def an_account(username, **details):
    return {"id": "1", "username": username, "acct": username, "display_name": "", "url": "", **details}


def bob_for_amce():
    return {"preferred_username": "o1", "sub": "o1", "person": "bob", "organization": "o1"}


def offered_to(user=None, initiator="alice", organization=None, offered="o1"):
    return {offered: {"offer": "f1",
                      "recipient_user": user,
                      "recipient_organization": organization,
                      "initiator": initiator}}


def both():
    return ["manager", "member"]


def days_ago(days):
    return datetime.now(timezone.utc) - timedelta(days=days)


def given_up(days, claims=1, parent=None, segment="acme"):
    return {(parent, segment): {"claims": claims, "released_at": days_ago(days)}}


def in_use(parent=None, segment="acme"):
    return {(parent, segment): {"claims": 1, "released_at": None}}


def published(fake_bus):
    return fake_bus.topic("organizations").published


def test_my_organizations_carry_my_roles(monkeypatch):
    store = FakeOrganizations([organization_row(), press(), organization_row("o3", "other_", "dave")],
                              [("o2", "bob", "member"), ("o2", "bob", "manager"), ("o3", "bob", "member")])

    response = as_user(monkeypatch, "bob", store).get("/organizations")

    assert response.json() == [{"id": "o3",
                                "handle": "other_",
                                "name": "AMCE Solutions",
                                "avatar": placeholder_avatar(),
                                "roles": ["member"],
                                "rights": ["edit"]},
                               {"id": "o2",
                                "handle": "press.amce_",
                                "name": "AMCE Press",
                                "avatar": placeholder_avatar(),
                                "roles": both(),
                                "rights": ["edit", "manage"]}]


def test_my_organizations_show_their_own_pictures(monkeypatch):
    store = FakeOrganizations([organization_row()], [("o1", "bob", "manager")])
    accounts = {"o1": an_account("amce_", avatar="https://profed.example/media/amce.png")}

    response = as_user(monkeypatch, "bob", store, accounts=accounts).get("/organizations")

    assert response.json()[0]["avatar"] == "https://profed.example/media/amce.png"


def test_an_owner_sees_the_ownership_first(monkeypatch):
    store = FakeOrganizations([organization_row()], [("o1", "alice", "member")])

    response = as_user(monkeypatch, "alice", store).get("/organizations")

    assert response.json()[0]["roles"] == ["owner", "member"]


def test_offers_to_me_are_listed(monkeypatch):
    store = FakeOrganizations([organization_row()], offers=offered_to("bob"))

    response = as_user(monkeypatch, "bob", store).get("/organizations/offers")

    assert response.json() == [{"organization": {"id": "o1",
                                                 "handle": "amce_",
                                                 "name": "AMCE Solutions",
                                                 "avatar": placeholder_avatar(),
                                                 "roles": [],
                                                 "segment": "amce"},
                                "offer": "f1",
                                "initiator": "alice",
                                "to": {"user": "bob"}}]


def beta(owner="bob"):
    return organization_row("o5", "beta_", owner, name="Beta")


def test_offers_to_an_organization_reach_who_manages_it(monkeypatch):
    store = FakeOrganizations([organization_row(), beta()], [("o5", "carol", "manager")], offered_to(organization="o5"))

    offers = {user: as_user(monkeypatch, user, store).get("/organizations/offers").json()
              for user in ("alice", "bob", "carol")}

    assert offers["alice"] == []
    assert [entry["to"] for entry in offers["bob"]] == [{"organization": "o5", "handle": "beta_"}]
    assert offers["carol"] == offers["bob"]


def test_the_identities_of_a_person_name_the_active_one(monkeypatch):
    store = FakeOrganizations([organization_row()], [("o1", "bob", "member")])
    accounts = {"bob": an_account("bob", display_name="Bob"), "o1": an_account("amce_", display_name="AMCE")}

    response = as_user(monkeypatch, "bob", store, accounts=accounts).get("/identities")

    assert response.json() == [{"identity": "person",
                                "name": "Bob",
                                "handle": "bob",
                                "avatar": placeholder_avatar(),
                                "active": True},
                               {"identity": "o1",
                                "name": "AMCE",
                                "handle": "amce_",
                                "avatar": placeholder_avatar(),
                                "active": False}]


def test_acting_for_an_organization_marks_it_active(monkeypatch):
    store = FakeOrganizations([organization_row()], [("o1", "bob", "member")])

    response = as_claims(monkeypatch, bob_for_amce(), store).get("/identities")

    assert [(entry["handle"], entry["active"]) for entry in response.json()] == [("bob", False), ("amce_", True)]


def test_managing_alone_is_no_identity(monkeypatch):
    store = FakeOrganizations([organization_row()], [("o1", "bob", "manager")])

    response = as_user(monkeypatch, "bob", store).get("/identities")

    assert [entry["identity"] for entry in response.json()] == ["person"]


def test_founding_a_root_organization(monkeypatch, fake_bus):
    response = as_user(monkeypatch, "alice", FakeOrganizations()).post("/organizations",
                                                                       data={"name": "amce", "display_name": "AMCE"})

    [event] = published(fake_bus)
    assert response.status_code == 202
    assert response.json() == {"id": event["object_id"], "handle": "amce_"}
    assert event["event_type"] == "founded"
    assert {key: event["payload"][key] for key in ("by", "segment", "owner", "name")} == {
        "by": "alice",
        "segment": "amce",
        "owner": {"user": "alice"},
        "name": "AMCE"}
    assert event["payload"]["private_key_pem"].startswith("-----BEGIN")
    assert naming("amce") in fake_bus.topic("organizations")._published_ids
    assert is_marked_as_organization(event["object_id"]) and event["object_id"] != "amce_"


def test_a_founding_without_display_name_has_no_name(monkeypatch, fake_bus):
    as_user(monkeypatch, "alice", FakeOrganizations()).post("/organizations", data={"name": "amce"})

    assert "name" not in published(fake_bus)[0]["payload"]


def test_a_taken_name_is_refused(monkeypatch, fake_bus):
    client = as_user(monkeypatch, "alice", FakeOrganizations())
    client.post("/organizations", data={"name": "amce"})

    response = client.post("/organizations", data={"name": "amce"})

    assert (response.status_code, response.json()["detail"]) == (409, "name_taken")
    assert len(published(fake_bus)) == 1


@pytest.mark.parametrize("name", ["", "AMCE", "amce_", "press.amce", "a b"])
def test_an_invalid_name_is_refused(monkeypatch, fake_bus, name):
    response = as_user(monkeypatch, "alice", FakeOrganizations()).post("/organizations", data={"name": name})

    assert (response.status_code, response.json()["detail"]) == (422, "invalid_name")
    assert published(fake_bus) == []


def test_the_moderators_name_is_reserved(monkeypatch, fake_bus):
    response = as_user(monkeypatch, "alice", FakeOrganizations()).post("/organizations", data={"name": "mod"})

    assert (response.status_code, response.json()["detail"]) == (422, "reserved_name")
    assert published(fake_bus) == []


def test_a_suborganization_belongs_to_its_parent(monkeypatch, fake_bus):
    store = FakeOrganizations([organization_row()], [("o1", "bob", "manager")])

    response = as_user(monkeypatch, "bob", store).post("/organizations", data={"name": "press", "parent": "o1"})

    [event] = published(fake_bus)
    assert response.json()["handle"] == "press.amce_"
    assert (event["payload"]["segment"], event["payload"]["owner"]) == ("press", {"organization": "o1"})
    assert naming("press", "o1") in fake_bus.topic("organizations")._published_ids


def test_a_member_does_not_found_suborganizations(monkeypatch, fake_bus):
    store = FakeOrganizations([organization_row()], [("o1", "bob", "member")])

    response = as_user(monkeypatch, "bob", store).post("/organizations", data={"name": "press", "parent": "o1"})

    assert response.status_code == 403
    assert published(fake_bus) == []


def test_an_unknown_parent_is_refused(monkeypatch, fake_bus):
    response = as_user(monkeypatch, "alice", FakeOrganizations()).post("/organizations",
                                                                       data={"name": "press", "parent": "o9"})

    assert response.status_code == 404


def test_anyone_signed_in_sees_the_profile(monkeypatch):
    store = FakeOrganizations([organization_row(summary="<p>We <strong>make</strong> things</p>")],
                              [("o1", "bob", "member")],
                              offered_to("carol"))

    body = as_user(monkeypatch, "dave", store).get("/organizations/o1").json()

    assert body["owner"] == {"user": "alice"}
    assert body["profile"]["note"] == "We **make** things"
    assert body["profile"]["languages"] == []
    assert body["my_roles"] == []
    assert body["rights"] == []
    assert body["avatar"] == placeholder_avatar()
    assert "roles" not in body and "offer" not in body and "suborganizations" not in body


def test_a_manager_also_sees_roles_and_offer(monkeypatch):
    store = FakeOrganizations([organization_row()],
                              [("o1", "bob", "manager"), ("o1", "carol", "member")],
                              offered_to("dave"))

    body = as_user(monkeypatch, "bob", store).get("/organizations/o1").json()

    assert body["my_roles"] == ["manager"]
    assert body["roles"] == [{"username": "bob", "role": "manager", "name": "bob", "avatar": placeholder_avatar()},
                             {"username": "carol", "role": "member", "name": "carol", "avatar": placeholder_avatar()}]
    assert body["offer"] == {"offer": "f1", "initiator": "alice", "to": {"user": "dave"}}


def test_the_people_with_roles_show_their_faces(monkeypatch):
    store = FakeOrganizations([organization_row()], [("o1", "carol", "member")])
    accounts = {"carol": an_account("carol", display_name="Carol", avatar="https://profed.example/media/carol.png")}

    body = as_user(monkeypatch, "alice", store, accounts=accounts).get("/organizations/o1").json()

    assert body["roles"] == [{"username": "carol",
                              "role": "member",
                              "name": "Carol",
                              "avatar": "https://profed.example/media/carol.png"}]


def test_the_suborganizations_are_listed_for_those_who_manage(monkeypatch):
    store = FakeOrganizations([organization_row(), press(), organization_row("o3", "lab.amce_", None, "o1")])
    accounts = {"o2": an_account("press.amce_", display_name="AMCE Press")}

    body = as_user(monkeypatch, "alice", store, accounts=accounts).get("/organizations/o1").json()

    assert body["suborganizations"] == [{"id": "o3",
                                         "handle": "lab.amce_",
                                         "name": "AMCE Solutions",
                                         "avatar": placeholder_avatar()},
                                        {"id": "o2",
                                         "handle": "press.amce_",
                                         "name": "AMCE Press",
                                         "avatar": placeholder_avatar()}]


@pytest.mark.parametrize("username, roles, expected",
                         [("alice", [], ["edit", "manage", "rename", "dispose"]),
                          ("bob", [("o1", "bob", "member")], ["edit"]),
                          ("bob", [("o1", "bob", "manager")], ["manage"]),
                          ("bob", [("o1", "bob", "manager"), ("o1", "bob", "member")], ["edit", "manage"]),
                          ("dave", [], [])])
def test_the_rights_tell_what_the_page_may_offer(monkeypatch, username, roles, expected):
    store = FakeOrganizations([organization_row()], roles)

    assert as_user(monkeypatch, username, store).get("/organizations/o1").json()["rights"] == expected


def test_a_moderator_may_dispose_of_a_foreign_organization(monkeypatch):
    store = moderated(organization_row(), roles=[("m1", "mia", "member")])

    body = as_user(monkeypatch, "mia", store).get("/organizations/o1").json()

    assert body["rights"] == ["dispose"]
    assert body["offer"] is None and "roles" not in body


def test_an_offer_to_an_organization_names_its_handle(monkeypatch):
    store = FakeOrganizations([organization_row(), beta()], offers=offered_to(organization="o5"))

    assert as_user(monkeypatch, "alice", store).get("/organizations/o1").json()["offer"]["to"] == {
        "organization": "o5", "handle": "beta_"}


def test_the_moderation_organization_is_never_disposed_of(monkeypatch):
    store = moderated()

    assert as_user(monkeypatch, "root", store).get("/organizations/m1").json()["rights"] == ["edit", "manage"]


def test_the_owner_of_the_parent_manages_a_suborganization(monkeypatch):
    store = FakeOrganizations([organization_row(), press()])

    assert as_user(monkeypatch, "alice", store).get("/organizations/o2").json()["rights"] == ["manage",
                                                                                              "rename",
                                                                                              "dispose"]


def test_a_suborganization_names_its_owner(monkeypatch):
    store = FakeOrganizations([organization_row(), press()])

    body = as_user(monkeypatch, "dave", store).get("/organizations/o2").json()

    assert body["owner"] == {"organization": "o1", "handle": "amce_"}


def test_the_industries_are_a_public_tree(monkeypatch):
    app = FastAPI()
    app.include_router(organizations_module.router)

    response = TestClient(app).get("/industries")

    assert [node["code"] for node in response.json()][:3] == ["A", "B", "C"]
    assert response.headers["cache-control"] == "public, max-age=86400"


@pytest.mark.parametrize("path, first", [("/countries", {"code": "AF", "name": "Afghanistan"}),
                                         ("/languages", {"code": "ab", "name": "Abkhazian"})])
def test_countries_and_languages_are_public_lists_by_name(path, first):
    app = FastAPI()
    app.include_router(organizations_module.router)

    response = TestClient(app).get(path)

    assert response.json()[0] == first
    assert response.headers["cache-control"] == "public, max-age=86400"


def located(country, **more):
    return {"locations[0][name]": "Lab", "locations[0][country]": country, **more}


def test_a_location_in_a_known_country_is_kept(monkeypatch, fake_bus):
    response = as_user(monkeypatch, "alice", amce()).patch("/organizations/o1", data=located("CH"))

    assert (response.status_code, response.json()["profile"]["locations"][0]["country"]) == (200, "CH")


def test_a_country_that_is_no_code_is_refused(monkeypatch, fake_bus):
    response = as_user(monkeypatch, "alice", amce()).patch("/organizations/o1", data=located("Switzerland"))

    assert (response.status_code, response.json()["detail"]) == (422, "unknown_country")
    assert published(fake_bus) == []


def test_a_country_written_before_the_codes_may_stay(monkeypatch, fake_bus):
    store = FakeOrganizations([organization_row(locations=[{"name": "Lab", "country": "Switzerland"}])])

    response = as_user(monkeypatch, "alice", store).patch("/organizations/o1",
                                                          data=located("Switzerland", slogan="We make things"))

    assert response.status_code == 200
    assert published(fake_bus)[0]["payload"]["profile"] == {"slogan": "We make things"}


def test_an_unknown_organization_is_not_found(monkeypatch):
    response = as_user(monkeypatch, "alice", FakeOrganizations()).get("/organizations/o9")

    assert (response.status_code, response.json()["detail"]) == (404, "unknown_organization")


def test_editing_writes_only_what_changed(monkeypatch, fake_bus):
    store = FakeOrganizations([organization_row(slogan="We make things")], [("o1", "bob", "member")])

    response = as_user(monkeypatch, "bob", store).patch("/organizations/o1",
                                                        data={"slogan": "We make things",
                                                              "note": "Since **1998**",
                                                              "industry": "C"})

    assert published(fake_bus) == [{"event_type": "profile_edited",
                                    "object_id": "o1",
                                    "payload": {"by": "bob",
                                                "profile": {"summary": "<p>Since <strong>1998</strong></p>",
                                                            "industry": "C"}}}]
    assert response.json()["profile"]["note"] == "Since **1998**"
    assert response.json()["profile"]["slogan"] == "We make things"


def test_an_unchanged_profile_writes_nothing(monkeypatch, fake_bus):
    store = amce()

    response = as_user(monkeypatch, "alice", store).patch("/organizations/o1", data={"display_name": "AMCE Solutions"})

    assert response.status_code == 200
    assert published(fake_bus) == []


def test_an_invalid_profile_is_refused(monkeypatch, fake_bus):
    response = as_user(monkeypatch, "alice", amce()).patch("/organizations/o1", data={"industry": "6201"})

    assert (response.status_code, response.json()["detail"]) == (422, "invalid_profile")
    assert published(fake_bus) == []


def test_a_year_that_is_no_number_is_refused(monkeypatch, fake_bus):
    response = as_user(monkeypatch, "alice", amce()).patch("/organizations/o1", data={"founded": "long ago"})

    assert response.status_code == 422


def test_a_manager_alone_does_not_edit_the_profile(monkeypatch, fake_bus):
    store = FakeOrganizations([organization_row()], [("o1", "bob", "manager")])

    response = as_user(monkeypatch, "bob", store).patch("/organizations/o1", data={"slogan": "Mine now"})

    assert (response.status_code, response.json()["detail"]) == (403, "not_permitted")
    assert published(fake_bus) == []


def test_the_owner_of_the_parent_is_no_member_of_a_suborganization(monkeypatch, fake_bus):
    client = as_user(monkeypatch, "alice", FakeOrganizations([organization_row(), press()]))

    response = client.patch("/organizations/o2", data={"slogan": "Mine now"})

    assert response.status_code == 403


def test_acting_for_an_organization_edits_with_the_rights_of_the_person(monkeypatch, fake_bus):
    store = FakeOrganizations([organization_row()], [("o1", "bob", "member")])

    response = as_claims(monkeypatch, bob_for_amce(), store).patch("/organizations/o1", data={"slogan": "Ours"})

    assert response.status_code == 200
    assert published(fake_bus)[0]["payload"] == {"by": "bob", "profile": {"slogan": "Ours"}}


def test_acting_for_an_organization_lists_its_suborganizations(monkeypatch):
    store = FakeOrganizations([organization_row(),
                               press(),
                               organization_row("o3", "tv.press.amce_", None, "o2"),
                               organization_row("o5", "beta_", "bob")],
                              [("o1", "bob", "member"), ("o1", "bob", "manager"), ("o2", "bob", "member")])

    response = as_claims(monkeypatch, bob_for_amce(), store).get("/organizations")

    assert response.json() == [{"id": "o2",
                                "handle": "press.amce_",
                                "name": "AMCE Press",
                                "avatar": placeholder_avatar(),
                                "roles": ["member"],
                                "rights": ["edit", "manage", "rename", "dispose"]}]


def test_a_member_sees_suborganizations_without_a_right_to_them(monkeypatch):
    store = FakeOrganizations([organization_row(), press()], [("o1", "bob", "member")])

    [listed] = as_claims(monkeypatch, bob_for_amce(), store).get("/organizations").json()

    assert (listed["handle"], listed["roles"], listed["rights"]) == ("press.amce_", [], [])


def test_acting_for_an_organization_shows_only_the_offers_to_it(monkeypatch):
    store = FakeOrganizations([organization_row(),
                               organization_row("o3", "gamma_", "carol"),
                               organization_row("o4", "delta_", "carol"),
                               organization_row("o5", "beta_", "bob"),
                               organization_row("o6", "zeta_", "carol")],
                              [("o1", "bob", "member"), ("o1", "bob", "manager")],
                              {**offered_to(organization="o1", offered="o3"),
                               **offered_to("bob", offered="o4"),
                               **offered_to(organization="o5", offered="o6")})

    def offers_as(claims):
        return [entry["organization"]["handle"]
                for entry in as_claims(monkeypatch, claims, store).get("/organizations/offers").json()]

    assert offers_as(bob_for_amce()) == ["gamma_"]
    assert offers_as({"preferred_username": "bob", "sub": "bob"}) == ["gamma_", "delta_", "zeta_"]


def test_acting_for_an_organization_founds_a_suborganization_of_it(monkeypatch, fake_bus):
    store = FakeOrganizations([organization_row()], [("o1", "bob", "member"), ("o1", "bob", "manager")])

    response = as_claims(monkeypatch, bob_for_amce(), store).post("/organizations", data={"name": "press"})

    [event] = published(fake_bus)
    assert (response.status_code, response.json()["handle"]) == (202, "press.amce_")
    assert (event["payload"]["by"], event["payload"]["owner"]) == ("bob", {"organization": "o1"})
    assert naming("press", "o1") in fake_bus.topic("organizations")._published_ids


def test_a_named_parent_goes_before_the_organization_acted_for(monkeypatch, fake_bus):
    store = FakeOrganizations([organization_row(), press()], [("o1", "bob", "member"), ("o1", "bob", "manager")])

    response = as_claims(monkeypatch, bob_for_amce(), store).post("/organizations", data={"name": "tv", "parent": "o2"})

    assert response.json()["handle"] == "tv.press.amce_"


def test_a_member_acting_for_an_organization_founds_nothing(monkeypatch, fake_bus):
    store = FakeOrganizations([organization_row()], [("o1", "bob", "member")])

    response = as_claims(monkeypatch, bob_for_amce(), store).post("/organizations", data={"name": "press"})

    assert (response.status_code, response.json()["detail"]) == (403, "not_permitted")
    assert published(fake_bus) == []


def tokens_published(fake_bus):
    return fake_bus.topic("oauth_tokens").published


def bob_with_a_token(monkeypatch, store, **details):
    return as_claims(monkeypatch,
                     {"preferred_username": "bob", "sub": "bob"},
                     store,
                     token={"token": "t-bob", "username": "bob", "client_id": "web", **details})


def test_a_member_gets_a_token_for_the_organization(monkeypatch, fake_bus):
    store = FakeOrganizations([organization_row()], [("o1", "bob", "member")])

    response = bob_with_a_token(monkeypatch, store).post("/organizations/o1/token")
    access_token = response.json()["access_token"]

    assert response.json() == {"access_token": access_token,
                               "token_type": "Bearer",
                               "organization": {"id": "o1", "handle": "amce_"}}
    assert tokens_published(fake_bus) == [{"event_type": "issued",
                                           "object_id": access_token,
                                           "payload": {"username": "bob",
                                                       "client_id": "web",
                                                       "organization": "o1",
                                                       "via": "t-bob"}}]
    assert oauth_projection.get_token(access_token)["via"] == "t-bob"


def test_the_owner_gets_a_token_for_the_organization(monkeypatch, fake_bus):
    client = bob_with_a_token(monkeypatch, FakeOrganizations([organization_row(owner_user="bob")]))

    response = client.post("/organizations/o1/token")

    assert response.status_code == 200


def test_a_manager_alone_gets_no_token_for_the_organization(monkeypatch, fake_bus):
    store = FakeOrganizations([organization_row()], [("o1", "bob", "manager")])

    response = bob_with_a_token(monkeypatch, store).post("/organizations/o1/token")

    assert (response.status_code, response.json()["detail"]) == (403, "not_permitted")
    assert tokens_published(fake_bus) == []


def test_a_token_for_an_organization_gets_no_further_token(monkeypatch, fake_bus):
    store = FakeOrganizations([organization_row()], [("o1", "bob", "member")])

    response = bob_with_a_token(monkeypatch, store, organization="o1").post("/organizations/o1/token")

    assert (response.status_code, response.json()["detail"]) == (403, "person_token_required")
    assert tokens_published(fake_bus) == []


def test_no_token_for_an_unknown_organization(monkeypatch, fake_bus):
    response = bob_with_a_token(monkeypatch, FakeOrganizations()).post("/organizations/o9/token")

    assert response.status_code == 404


def known_accounts(monkeypatch, *usernames):
    async def fetch(username):
        return {"username": username} if username in usernames else None

    monkeypatch.setattr(actors_storage, "storage", AsyncMock(return_value=SimpleNamespace(fetch=fetch)))


async def test_a_known_person_receives_roles(monkeypatch):
    known_accounts(monkeypatch, "bob", "amce_")

    assert await organizations_module.known_user("bob")


async def test_an_organization_receives_no_roles(monkeypatch):
    known_accounts(monkeypatch, "bob", "amce_")

    assert not await organizations_module.known_user("amce_")


async def test_an_unknown_name_receives_no_roles(monkeypatch):
    known_accounts(monkeypatch, "bob", "amce_")

    assert not await organizations_module.known_user("zoe")


def test_granting_a_role(monkeypatch, fake_bus):
    response = as_user(monkeypatch, "alice", amce()).put("/organizations/o1/roles/bob/member")

    assert response.status_code == 202
    assert published(fake_bus) == [{"event_type": "role_granted",
                                    "object_id": "o1",
                                    "payload": {"by": "alice", "user": "bob", "role": "member"}}]


def test_a_role_held_already_is_not_granted_again(monkeypatch, fake_bus):
    store = FakeOrganizations([organization_row()], [("o1", "bob", "member")])

    as_user(monkeypatch, "alice", store).put("/organizations/o1/roles/bob/member")

    assert published(fake_bus) == []


def test_an_unknown_role_is_refused(monkeypatch, fake_bus):
    response = as_user(monkeypatch, "alice", amce()).put("/organizations/o1/roles/bob/owner")

    assert (response.status_code, response.json()["detail"]) == (422, "unknown_role")


def test_a_role_for_an_unknown_user_is_refused(monkeypatch, fake_bus):
    response = as_user(monkeypatch, "alice", amce()).put("/organizations/o1/roles/zoe/member")

    assert (response.status_code, response.json()["detail"]) == (404, "unknown_user")
    assert published(fake_bus) == []


def test_a_member_does_not_grant_roles(monkeypatch, fake_bus):
    store = FakeOrganizations([organization_row()], [("o1", "bob", "member")])

    response = as_user(monkeypatch, "bob", store).put("/organizations/o1/roles/carol/member")

    assert response.status_code == 403


def test_revoking_a_role(monkeypatch, fake_bus):
    store = FakeOrganizations([organization_row()], [("o1", "bob", "manager")])

    as_user(monkeypatch, "alice", store).delete("/organizations/o1/roles/bob/manager")

    assert published(fake_bus) == [{"event_type": "role_revoked",
                                    "object_id": "o1",
                                    "payload": {"by": "alice", "user": "bob", "role": "manager"}}]


def test_a_role_not_held_is_not_revoked(monkeypatch, fake_bus):
    as_user(monkeypatch, "alice", amce()).delete("/organizations/o1/roles/bob/manager")

    assert published(fake_bus) == []


def test_offering_a_root_organization_to_another_user(monkeypatch, fake_bus):
    response = as_user(monkeypatch, "alice", amce()).post("/organizations/o1/transfer", data={"to": "bob"})

    [event] = published(fake_bus)
    assert response.status_code == 202
    assert event["event_type"] == "transfer_offered"
    assert event["payload"] == {"by": "alice", "offer": response.json()["offer"], "to": {"user": "bob"}}


def family(*roles, offers=None):
    return FakeOrganizations([organization_row(),
                              press(),
                              organization_row("o3", "de.press.amce_", None, "o2"),
                              beta()],
                             roles,
                             offers)


def offering(monkeypatch, organization, to, username="alice", store=None):
    return as_user(monkeypatch, username, store or family()).post(f"/organizations/{organization}/transfer",
                                                                  data={"to": to})


@pytest.mark.parametrize("organization, to, recipient", [("o1", "beta_", {"organization": "o5"}),
                                                         ("o2", "beta_", {"organization": "o5"}),
                                                         ("o2", "bob", {"user": "bob"}),
                                                         ("o2", "alice", {"user": "alice"})])
def test_every_organization_goes_to_persons_and_organizations(monkeypatch, fake_bus, organization, to, recipient):
    response = offering(monkeypatch, organization, to)

    assert response.status_code == 202
    assert published(fake_bus) == [{"event_type": "transfer_offered",
                                    "object_id": organization,
                                    "payload": {"by": "alice", "offer": response.json()["offer"], "to": recipient}}]


@pytest.mark.parametrize("organization, to", [("o1", "alice"), ("o2", "amce_")])
def test_an_owner_does_not_offer_to_itself(monkeypatch, fake_bus, organization, to):
    response = offering(monkeypatch, organization, to)

    assert (response.status_code, response.json()["detail"]) == (422, "already_owner")
    assert published(fake_bus) == []


@pytest.mark.parametrize("to, detail", [("zoe", "unknown_user"),
                                        ("zoe_", "unknown_organization"),
                                        ("", "unknown_user")])
def test_an_offer_to_nobody_is_refused(monkeypatch, fake_bus, to, detail):
    response = offering(monkeypatch, "o1", to)

    assert (response.status_code, response.json()["detail"]) == (404, detail)
    assert published(fake_bus) == []


@pytest.mark.parametrize("to", ["amce_", "press.amce_", "de.press.amce_"])
def test_an_organization_never_belongs_to_itself(monkeypatch, fake_bus, to):
    response = offering(monkeypatch, "o1", to)

    assert (response.status_code, response.json()["detail"]) == (422, "circular")
    assert published(fake_bus) == []


def test_open_offers_count_as_if_they_were_accepted(monkeypatch, fake_bus):
    response = offering(monkeypatch, "o1", "beta_", store=family(offers=offered_to(organization="o3", offered="o5")))

    assert (response.status_code, response.json()["detail"]) == (422, "circular")


def test_a_manager_does_not_give_the_organization_away(monkeypatch, fake_bus):
    store = FakeOrganizations([organization_row()], [("o1", "bob", "manager")])

    response = as_user(monkeypatch, "bob", store).post("/organizations/o1/transfer", data={"to": "carol"})

    assert response.status_code == 403


def test_withdrawing_an_offer(monkeypatch, fake_bus):
    store = FakeOrganizations([organization_row()], offers=offered_to("bob"))

    response = as_user(monkeypatch, "alice", store).delete("/organizations/o1/transfer")

    assert response.status_code == 202
    assert published(fake_bus) == [{"event_type": "transfer_withdrawn",
                                    "object_id": "o1",
                                    "payload": {"by": "alice", "offer": "f1"}}]


def test_withdrawing_without_offer_is_not_found(monkeypatch, fake_bus):
    response = as_user(monkeypatch, "alice", amce()).delete("/organizations/o1/transfer")

    assert (response.status_code, response.json()["detail"]) == (404, "no_offer")


def accepting(monkeypatch, username, store, organization="o1", name="", names=None):
    return as_user(monkeypatch, username, store, names=names).post(f"/organizations/{organization}/transfer/accept",
                                                                   data={"name": name})


@pytest.mark.parametrize("initiator", ["alice", "mia"])
def test_an_accepted_transfer_names_who_started_it(monkeypatch, fake_bus, initiator):
    store = FakeOrganizations([organization_row()], offers=offered_to("bob", initiator))

    response = accepting(monkeypatch, "bob", store)

    assert (response.status_code, response.json()) == (202, {"id": "o1", "handle": "amce_"})
    assert published(fake_bus) == [{"event_type": "transfer_accepted",
                                    "object_id": "o1",
                                    "payload": {"by": "bob",
                                                "offer": "f1",
                                                "initiator": initiator,
                                                "to": {"user": "bob"}}}]
    assert fake_bus.topic("organizations")._published_ids == set()


def accepted_by(user, to, segment):
    return {"by": user, "offer": "f1", "initiator": "alice", "to": to, "segment": segment}


@pytest.mark.parametrize("name, segment", [("", "press"), ("press", "press"), (" media ", "media")])
def test_a_suborganization_becomes_one_of_its_own(monkeypatch, fake_bus, name, segment):
    response = accepting(monkeypatch, "bob", family(offers=offered_to("bob", offered="o2")), "o2", name)

    assert (response.status_code, response.json()) == (202, {"id": "o2", "handle": f"{segment}_"})
    assert published(fake_bus)[0]["payload"] == accepted_by("bob", {"user": "bob"}, segment)
    assert fake_bus.topic("organizations")._published_ids == {naming(segment)}


@pytest.mark.parametrize("user", ["bob", "carol"])
def test_who_manages_an_organization_takes_another_one_in(monkeypatch, fake_bus, user):
    store = family(("o5", "carol", "manager"), offers=offered_to(organization="o5"))

    response = accepting(monkeypatch, user, store, "o1", "acme")

    assert (response.status_code, response.json()["handle"]) == (202, "acme.beta_")
    assert published(fake_bus)[0]["payload"] == accepted_by(user, {"organization": "o5"}, "acme")
    assert fake_bus.topic("organizations")._published_ids == {naming("acme", "o5")}


def test_a_new_owner_may_choose_a_new_name(monkeypatch, fake_bus):
    response = accepting(monkeypatch, "bob", family(offers=offered_to("bob")), name="acme")

    assert response.json()["handle"] == "acme_"
    assert published(fake_bus)[0]["payload"] == accepted_by("bob", {"user": "bob"}, "acme")
    assert fake_bus.topic("organizations")._published_ids == {naming("acme")}


@pytest.mark.parametrize("name, names, status_code, detail", [("acme", in_use(), 409, "name_taken"),
                                                              ("mod", None, 422, "reserved_name"),
                                                              ("Acme", None, 422, "invalid_name")])
def test_a_name_that_is_not_free_is_refused(monkeypatch, fake_bus, name, names, status_code, detail):
    response = accepting(monkeypatch, "bob", family(offers=offered_to("bob")), name=name, names=names)

    assert (response.status_code, response.json()["detail"]) == (status_code, detail)
    assert published(fake_bus) == []


def test_the_name_has_to_be_free_where_it_is_going(monkeypatch, fake_bus):
    store = family(offers=offered_to(organization="o5"))

    assert accepting(monkeypatch, "bob", store, names=in_use("o5", "amce")).status_code == 409
    assert accepting(monkeypatch, "bob", store, names=in_use(None, "amce")).status_code == 202


def test_only_one_of_two_new_owners_gets_a_free_name(monkeypatch, fake_bus):
    store = family(offers={**offered_to("bob", offered="o2"), **offered_to("bob", offered="o1")})

    assert accepting(monkeypatch, "bob", store, "o2", "acme").status_code == 202

    second = accepting(monkeypatch, "bob", store, "o1", "acme")
    assert (second.status_code, second.json()["detail"]) == (409, "name_taken")
    assert len(published(fake_bus)) == 1


def test_the_recipient_declines_an_offer(monkeypatch, fake_bus):
    store = FakeOrganizations([organization_row()], offers=offered_to("bob"))

    response = as_user(monkeypatch, "bob", store).post("/organizations/o1/transfer/decline")

    assert response.status_code == 202
    assert published(fake_bus) == [{"event_type": "transfer_declined",
                                    "object_id": "o1",
                                    "payload": {"by": "bob", "offer": "f1"}}]


@pytest.mark.parametrize("answer", ["accept", "decline"])
def test_nobody_else_answers_an_offer(monkeypatch, fake_bus, answer):
    store = FakeOrganizations([organization_row()], offers=offered_to("bob"))

    response = as_user(monkeypatch, "carol", store).post(f"/organizations/o1/transfer/{answer}")

    assert response.status_code == 404
    assert published(fake_bus) == []


@pytest.mark.parametrize("answer", ["accept", "decline"])
def test_members_do_not_answer_for_their_organization(monkeypatch, fake_bus, answer):
    store = family(("o5", "carol", "member"), offers=offered_to(organization="o5"))

    response = as_user(monkeypatch, "carol", store).post(f"/organizations/o1/transfer/{answer}")

    assert (response.status_code, response.json()["detail"]) == (404, "no_offer")
    assert published(fake_bus) == []


def test_an_organization_declines_through_its_owner(monkeypatch, fake_bus):
    store = family(offers=offered_to(organization="o5"))

    assert as_user(monkeypatch, "bob", store).post("/organizations/o1/transfer/decline").status_code == 202
    assert published(fake_bus)[0]["payload"] == {"by": "bob", "offer": "f1"}


def test_one_deletion_stands_for_the_suborganizations_as_well(monkeypatch, fake_bus):
    response = as_user(monkeypatch, "alice", family()).delete("/organizations/o1")

    assert response.status_code == 202
    assert published(fake_bus) == [{"event_type": "deleted", "object_id": "o1", "payload": {"by": "alice"}}]


def test_a_manager_of_the_parent_deletes_a_suborganization(monkeypatch, fake_bus):
    store = FakeOrganizations([organization_row(), press()], [("o1", "bob", "manager")])

    as_user(monkeypatch, "bob", store).delete("/organizations/o2")

    assert [event["object_id"] for event in published(fake_bus)] == ["o2"]


def test_a_manager_does_not_delete_the_organization_itself(monkeypatch, fake_bus):
    store = FakeOrganizations([organization_row()], [("o1", "bob", "manager")])

    response = as_user(monkeypatch, "bob", store).delete("/organizations/o1")

    assert response.status_code == 403
    assert published(fake_bus) == []


def handles(deactivate, path):
    app = FastAPI()
    profed.mount_routers(app, deactivate)
    scope = {"type": "http", "method": "GET", "path": path, "path_params": {}, "root_path": "", "headers": []}
    return any(route.matches(scope)[0] != Match.NONE for route in app.routes)


def test_the_organizations_are_mounted_under_the_profed_prefix():
    assert handles([], "/profed/organizations/o1")


def test_the_organizations_can_be_deactivated():
    assert not handles(["organizations"], "/profed/organizations/o1")


def moderated(*rows, roles=(), offers=None):
    return FakeOrganizations([organization_row("m1", "mod_", "root"), *rows], [*roles], offers)


@pytest.mark.parametrize("moderator, roles", [("mia", [("m1", "mia", "member")]), ("root", [])])
def test_a_moderator_deletes_any_organization(monkeypatch, fake_bus, moderator, roles):
    store = moderated(organization_row(), press(), roles=roles)

    response = as_user(monkeypatch, moderator, store).delete("/organizations/o1")

    assert response.status_code == 202
    assert [(event["object_id"], event["payload"]) for event in published(fake_bus)] == [("o1", {"by": moderator})]


def test_a_manager_of_the_moderators_does_not_moderate(monkeypatch, fake_bus):
    store = moderated(organization_row(), roles=[("m1", "max", "manager")])

    response = as_user(monkeypatch, "max", store).delete("/organizations/o1")

    assert response.status_code == 403
    assert published(fake_bus) == []


def test_without_moderators_nobody_moderates(monkeypatch, fake_bus):
    store = FakeOrganizations([organization_row(), organization_row("o3", "other_", "dave")])

    response = as_user(monkeypatch, "dave", store).delete("/organizations/o1")

    assert response.status_code == 403


def test_a_moderator_offers_an_organization_to_someone_else(monkeypatch, fake_bus):
    store = moderated(organization_row(), roles=[("m1", "mia", "member")])

    response = as_user(monkeypatch, "mia", store).post("/organizations/o1/transfer", data={"to": "bob"})

    [event] = published(fake_bus)
    assert response.status_code == 202
    assert event["payload"] == {"by": "mia", "offer": response.json()["offer"], "to": {"user": "bob"}}


def test_a_moderator_withdraws_an_offer(monkeypatch, fake_bus):
    store = moderated(organization_row(), roles=[("m1", "mia", "member")], offers=offered_to("bob"))

    as_user(monkeypatch, "mia", store).delete("/organizations/o1/transfer")

    assert published(fake_bus) == [{"event_type": "transfer_withdrawn",
                                    "object_id": "o1",
                                    "payload": {"by": "mia", "offer": "f1"}}]


def test_a_moderator_does_not_edit_the_profile(monkeypatch, fake_bus):
    store = moderated(organization_row(), roles=[("m1", "mia", "member")])

    response = as_user(monkeypatch, "mia", store).patch("/organizations/o1", data={"slogan": "Moderated"})

    assert response.status_code == 403


@pytest.mark.parametrize("change", ["delete", "transfer"])
def test_the_moderators_stay(monkeypatch, fake_bus, change):
    client = as_user(monkeypatch, "root", moderated())

    response = (client.delete("/organizations/m1")
                if change == "delete" else
                client.post("/organizations/m1/transfer", data={"to": "bob"}))

    assert (response.status_code, response.json()["detail"]) == (422, "moderation_organization")
    assert published(fake_bus) == []


def test_the_moderators_may_have_suborganizations(monkeypatch, fake_bus):
    response = as_user(monkeypatch, "root", moderated()).post("/organizations", data={"name": "abuse", "parent": "m1"})

    assert response.json()["handle"] == "abuse.mod_"


def suborganizations_with(monkeypatch, **accounts):
    store = FakeOrganizations([organization_row(), organization_row("o2", "press.amce_", None, "o1", name=None)])

    return as_user(monkeypatch, "alice", store, accounts=accounts).get("/organizations/o1").json()["suborganizations"]


def test_a_suborganization_shows_the_account_at_its_address(monkeypatch):
    press_account = an_account("press.amce_", display_name="AMCE Press", avatar="https://profed.example/media/p.png")

    assert suborganizations_with(monkeypatch, o2=press_account) == [{"id": "o2",
                                                                     "handle": "press.amce_",
                                                                     "name": "AMCE Press",
                                                                     "avatar": "https://profed.example/media/p.png"}]


def test_a_suborganization_without_account_and_name_shows_its_handle(monkeypatch):
    assert suborganizations_with(monkeypatch)[0]["name"] == "press.amce_"


def test_a_suborganization_may_carry_the_name_of_the_moderators(monkeypatch, fake_bus):
    response = as_user(monkeypatch, "alice", amce()).post("/organizations", data={"name": "mod", "parent": "o1"})

    assert (response.status_code, response.json()["handle"]) == (202, "mod.amce_")


def renaming(monkeypatch, username="alice", store=None, names=None, organization="o1", name="acme"):
    return as_user(monkeypatch, username, store or amce(), names=names).put(f"/organizations/{organization}/name",
                                                                            data={"name": name})


def test_the_owner_renames(monkeypatch, fake_bus):
    response = renaming(monkeypatch, name=" acme ")

    assert (response.status_code, response.json()) == (202, {"id": "o1", "handle": "acme_"})
    assert published(fake_bus) == [{"event_type": "renamed",
                                    "object_id": "o1",
                                    "payload": {"by": "alice", "segment": "acme"}}]
    assert naming("acme") in fake_bus.topic("organizations")._published_ids


def test_a_suborganization_changes_only_its_own_part(monkeypatch, fake_bus):
    store = FakeOrganizations([organization_row(), press()], [("o1", "bob", "manager")])

    response = renaming(monkeypatch, "bob", store, organization="o2", name="media")

    assert (response.status_code, response.json()["handle"]) == (202, "media.amce_")
    assert published(fake_bus)[0]["payload"] == {"by": "bob", "segment": "media", "parent": "o1"}
    assert naming("media", "o1") in fake_bus.topic("organizations")._published_ids


def test_a_manager_does_not_rename(monkeypatch, fake_bus):
    store = FakeOrganizations([organization_row()], [("o1", "bob", "manager"), ("o1", "bob", "member")])

    response = renaming(monkeypatch, "bob", store)

    assert (response.status_code, published(fake_bus)) == (403, [])


def test_a_moderator_does_not_rename(monkeypatch, fake_bus):
    response = renaming(monkeypatch, "mia", moderated(organization_row(), roles=[("m1", "mia", "member")]))

    assert (response.status_code, published(fake_bus)) == (403, [])


def test_the_moderators_keep_their_handle(monkeypatch, fake_bus):
    response = renaming(monkeypatch, "root", moderated(), organization="m1")

    assert (response.status_code, response.json()["detail"]) == (422, "moderation_organization")
    assert published(fake_bus) == []


def test_an_unknown_organization_is_not_renamed(monkeypatch, fake_bus):
    assert renaming(monkeypatch, organization="o9").status_code == 404


@pytest.mark.parametrize("name, detail", [("amce", "same_name"),
                                          ("mod", "reserved_name"),
                                          ("Acme", "invalid_name"),
                                          ("press.acme", "invalid_name"),
                                          ("", "invalid_name")])
def test_a_name_that_cannot_be_is_refused(monkeypatch, fake_bus, name, detail):
    response = renaming(monkeypatch, name=name)

    assert (response.status_code, response.json()["detail"]) == (422, detail)
    assert published(fake_bus) == []


def test_a_name_in_use_is_refused(monkeypatch, fake_bus):
    response = renaming(monkeypatch, names=in_use())

    assert (response.status_code, response.json()["detail"]) == (409, "name_taken")
    assert published(fake_bus) == []


def test_a_name_in_use_elsewhere_is_free_here(monkeypatch, fake_bus):
    assert renaming(monkeypatch, names=in_use(parent="o7")).status_code == 202


def locked_until(response):
    assert (response.status_code, response.json()["detail"]["error"]) == (409, "name_locked")
    return datetime.fromisoformat(response.json()["detail"]["until"])


def test_a_name_given_up_lately_is_locked(monkeypatch, fake_bus):
    until = locked_until(renaming(monkeypatch, names=given_up(364)))

    assert timedelta(hours=23) < until - datetime.now(timezone.utc) < timedelta(hours=25)
    assert published(fake_bus) == []


def test_a_name_given_up_long_ago_is_free_again(monkeypatch, fake_bus):
    assert renaming(monkeypatch, names=given_up(366, claims=3)).status_code == 202
    assert naming("acme", None, 3) in fake_bus.topic("organizations")._published_ids


def test_the_lock_follows_the_setting_of_today(monkeypatch, fake_bus):
    client = as_user(monkeypatch, "alice", amce(), names=given_up(0))
    monkeypatch.setitem(cfg, "organization_name_lock_days", 0.0)

    assert client.put("/organizations/o1/name", data={"name": "acme"}).status_code == 202


def test_founding_respects_the_lock_as_well(monkeypatch, fake_bus):
    client = as_user(monkeypatch, "bob", FakeOrganizations(), names=given_up(1))

    locked_until(client.post("/organizations", data={"name": "acme"}))
    assert published(fake_bus) == []


def test_only_one_of_two_gets_a_free_name(monkeypatch, fake_bus):
    store = FakeOrganizations([organization_row(), organization_row("o5", "other_", "bob")])

    assert renaming(monkeypatch, "alice", store).status_code == 202

    second = renaming(monkeypatch, "bob", store, organization="o5")
    assert (second.status_code, second.json()["detail"]) == (409, "name_taken")
    assert len(published(fake_bus)) == 1


def test_the_page_learns_the_own_part_and_the_lock(monkeypatch):
    client = as_user(monkeypatch, "alice", FakeOrganizations([organization_row(), press()]))
    monkeypatch.setitem(cfg, "organization_name_lock_days", 30.0)

    body = client.get("/organizations/o2").json()

    assert (body["handle"], body["segment"], body["name_lock_days"]) == ("press.amce_", "press", 30.0)

