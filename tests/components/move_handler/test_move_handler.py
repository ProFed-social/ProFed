# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock

import pytest

from profed.components import move_handler
from profed.components.move_handler import following as following_module
from profed.components.move_handler import projections
from profed.components.move_handler import storage as storage_module

from _fakes import configured


class FakeMoveStorage:
    def __init__(self):
        self.follows = {}
        self.actors = {}
        self.moves = {}

    async def followed(self, follower, following, accepted_at, follow_activity_id):
        before = self.follows.get((follower, following), (None, None))
        self.follows[(follower, following)] = (before[0] or accepted_at, follow_activity_id or before[1])

    async def unfollowed(self, follower, following):
        self.follows.pop((follower, following), None)

    async def described(self, actor_url, moved_to, also_known_as):
        self.actors[actor_url] = (moved_to, also_known_as)

    async def announced(self, activity_id, follower, source, target, received_at):
        self.moves.setdefault((activity_id, follower), (source, target, received_at))

    async def confirmed(self, actor_url):
        def began(follower, source):
            return self.follows.get((follower, source), (None, None))[0]

        return [{"activity_id": activity_id,
                 "follower": follower,
                 "source": source,
                 "target": target,
                 "follow_activity_id": self.follows[(follower, source)][1],
                 "follows_target": (follower, target) in self.follows}
                for (activity_id, follower), (source, target, received_at) in self.moves.items()
                if (actor_url in (source, target) and
                    self.actors.get(source, (None, []))[0] in (None, target) and
                    source in self.actors.get(target, (None, []))[1] and
                    began(follower, source) is not None and
                    began(follower, source) <= received_at)]


@pytest.fixture(autouse=True)
def instance():
    with configured({"profed": {"run": ""}, "web_server": {"domain": "profed.example"}}):
        yield


@pytest.fixture(autouse=True)
def store(monkeypatch):
    fake = FakeMoveStorage()
    monkeypatch.setattr(storage_module, "storage", AsyncMock(return_value=fake))
    return fake


def local(name):
    return f"https://profed.example/actors/{name}"


def old():
    return "https://old.example/users/acme"


def new():
    return "https://new.example/users/acme"


def at(minute):
    return datetime(2026, 12, 24, tzinfo=timezone.utc) + timedelta(minutes=minute)


def following(minute, event_type, follower, target, **payload):
    return (minute, event_type, f"{follower}|{target}", at(minute), payload)


def described(sequence_id, actor_url, **actor):
    return (sequence_id, "discovered", str(sequence_id), at(sequence_id), {"actor_url": actor_url, "actor_data": actor})


def moved_away():
    return described(1, old(), movedTo=new())


def acknowledged():
    return described(2, new(), alsoKnownAs=[old()])


def move(minute, username="alice", activity_id="https://old.example/users/acme#moves/1", **changes):
    return (minute,
            "Move",
            activity_id,
            at(minute),
            {"username": username, "activity": {"actor": old(), "object": old(), "target": new(), **changes}})


async def replayed(fake_bus, follows=(), actors=(), moves=()):
    fake_bus.topic("followers").messages = list(follows)
    fake_bus.topic("remote_actors").messages = list(actors)
    fake_bus.topic("incoming_activities").messages = list(moves)
    await projections.rebuild_followers()
    await projections.rebuild_actors()
    await projections.rebuild_moves()


def edges(fake_bus):
    return [(event["event_type"], *event["object_id"].split("|")) for event in fake_bus.topic("followers").published]


def activities(fake_bus):
    return [(event["event_type"], event["payload"]) for event in fake_bus.topic("raw_activities").published]


def alice_follows(minute=1, **payload):
    return following(minute, "accepted", local("alice"), old(), **payload)


async def test_a_follower_follows_the_new_account_and_leaves_the_old_one(fake_bus):
    await replayed(fake_bus,
                   [alice_follows(follow_activity_id=f"{local('alice')}#follows/7")],
                   [moved_away(), acknowledged()],
                   [move(5)])

    assert edges(fake_bus) == [("requested", local("alice"), new()), ("deleted", local("alice"), old())]
    [(follow, asked), (undo, left)] = activities(fake_bus)
    assert (follow, asked) == ("Follow", {"username": "alice", "activity": {"actor": local("alice"), "object": new()}})
    assert (undo, left) == ("Undo",
                            {"username": "alice",
                             "activity": {"actor": local("alice"),
                                          "object": {"id": f"{local('alice')}#follows/7",
                                                     "type": "Follow",
                                                     "actor": local("alice"),
                                                     "object": old()}}})


async def test_the_follow_can_be_undone_by_the_id_it_was_sent_with(fake_bus):
    await replayed(fake_bus, [alice_follows()], [moved_away(), acknowledged()], [move(5)])

    [sent, _] = fake_bus.topic("raw_activities").published
    [requested, _] = fake_bus.topic("followers").published
    assert requested["payload"] == {"follow_activity_id": sent["object_id"]}
    assert sent["object_id"].startswith(f"{local('alice')}#follows/")


async def test_a_follow_without_a_known_id_is_undone_all_the_same(fake_bus):
    await replayed(fake_bus, [alice_follows()], [moved_away(), acknowledged()], [move(5)])

    assert activities(fake_bus)[1][1]["activity"]["object"]["id"] == f"{local('alice')}#follows/unknown"


@pytest.mark.parametrize("actors", [[],
                                    [moved_away()],
                                    [moved_away(), described(2, new(), alsoKnownAs=["https://old.example/users/x"])],
                                    [described(1, old(), movedTo="https://else.example/users/x"), acknowledged()],
                                    [moved_away(), acknowledged(), described(3, new())]])
async def test_nothing_happens_unless_the_new_account_agrees_and_the_old_one_does_not_object(fake_bus, actors):
    await replayed(fake_bus, [alice_follows()], actors, [move(5)])

    assert edges(fake_bus) == [] and activities(fake_bus) == []


@pytest.mark.parametrize("actors", [[acknowledged()],
                                    [described(1, old()), acknowledged()],
                                    [moved_away(), acknowledged(), described(3, old())]])
async def test_the_old_account_need_not_repeat_where_it_moved(fake_bus, actors):
    await replayed(fake_bus, [alice_follows()], actors, [move(5)])

    assert edges(fake_bus) == [("requested", local("alice"), new()), ("deleted", local("alice"), old())]


async def test_the_new_account_may_agree_after_a_move_the_old_one_does_not_repeat(fake_bus):
    await replayed(fake_bus, [alice_follows()], [described(1, old())], [move(5)])
    assert edges(fake_bus) == []

    await projections.discovered("x", acknowledged()[4])

    assert [event for event, *_ in edges(fake_bus)] == ["requested", "deleted"]


@pytest.mark.parametrize("last", [moved_away(), acknowledged()])
async def test_a_confirmation_may_arrive_after_the_move(fake_bus, store, last):
    await replayed(fake_bus, [alice_follows()], [], [move(5)])
    await store.described(old(), new(), [])
    await store.described(new(), None, [old()])

    await projections.discovered("x", last[4])

    assert [event for event, *_ in edges(fake_bus)] == ["requested", "deleted"]


async def test_who_follows_the_new_account_already_only_leaves_the_old_one(fake_bus):
    await replayed(fake_bus,
                   [alice_follows(), following(2, "requested", local("alice"), new())],
                   [moved_away(), acknowledged()],
                   [move(5)])

    assert edges(fake_bus) == [("deleted", local("alice"), old())]
    assert [event for event, _ in activities(fake_bus)] == ["Undo"]


@pytest.mark.parametrize("follows", [[],
                                     [following(1, "requested", local("alice"), old())],
                                     [alice_follows(), following(2, "deleted", local("alice"), old())],
                                     [alice_follows(), following(2, "rejected", local("alice"), old())],
                                     [alice_follows(6)],
                                     [following(1, "accepted", local("bob"), old())],
                                     [following(1, "accepted", "https://else.example/actors/alice", old())]])
async def test_only_who_followed_when_the_move_came_goes_along(fake_bus, follows):
    await replayed(fake_bus, follows, [moved_away(), acknowledged()], [move(5)])

    assert edges(fake_bus) == []


@pytest.mark.parametrize("event_type", ["requested", "accepted"])
async def test_only_local_followers_are_kept(fake_bus, store, event_type):
    await replayed(fake_bus, [following(1, event_type, "https://else.example/actors/alice", old()),
                              following(2, event_type, local("alice"), old())])

    assert list(store.follows) == [(local("alice"), old())]


async def test_a_second_acceptance_does_not_make_a_follower_younger(fake_bus):
    await replayed(fake_bus, [alice_follows(1), alice_follows(6)], [moved_away(), acknowledged()], [move(5)])

    assert len(edges(fake_bus)) == 2


async def test_every_follower_goes_along_once(fake_bus):
    follows = [alice_follows(), following(2, "accepted", local("4f2a_"), old())]

    await replayed(fake_bus,
                   follows,
                   [moved_away(), acknowledged()],
                   [move(5), move(6), move(7, "4f2a_"), move(8, "4f2a_")])

    assert edges(fake_bus) == [("requested", local("alice"), new()),
                               ("deleted", local("alice"), old()),
                               ("requested", local("4f2a_"), new()),
                               ("deleted", local("4f2a_"), old())]


async def test_following_the_old_account_again_is_respected(fake_bus, store):
    await replayed(fake_bus, [alice_follows()], [moved_away(), acknowledged()], [move(5)])
    again = [alice_follows(), following(6, "deleted", local("alice"), old()), alice_follows(7)]

    store.follows.clear()
    await replayed(fake_bus, again, [moved_away(), acknowledged()], [move(5)])

    assert len(edges(fake_bus)) == 2


async def test_a_move_on_behalf_of_somebody_else_is_ignored(fake_bus, store):
    await replayed(fake_bus, [alice_follows()], [moved_away(), acknowledged()], [move(5, object=new())])

    assert store.moves == {} and edges(fake_bus) == []


async def test_an_actor_that_never_moved_asks_for_nothing(fake_bus, store):
    store.confirmed = AsyncMock(return_value=[])

    await replayed(fake_bus, [], [described(1, old())])

    store.confirmed.assert_not_awaited()


async def test_the_followers_are_known_before_the_actors_and_the_moves(monkeypatch):
    order = []

    def noting(name):
        return AsyncMock(side_effect=lambda: order.append(name))

    batch = MagicMock(__aenter__=AsyncMock(), __aexit__=AsyncMock(return_value=False))
    monkeypatch.setattr(storage_module, "init", AsyncMock())
    monkeypatch.setattr(storage_module,
                        "storage",
                        AsyncMock(return_value=MagicMock(ensure_schema=noting("schema"),
                                                         batched=MagicMock(return_value=batch))))
    names = [f"{step}_{topic}" for step in ("rebuild", "handle") for topic in ("followers", "actors", "moves")]
    for name in names:
        monkeypatch.setattr(move_handler, name, noting(name))

    await move_handler.MoveHandler({}, lambda: order.append("ready"))

    assert order == ["schema", *names[:3], "ready", *names[3:]]


async def test_a_request_is_recorded_before_it_is_sent(fake_bus, monkeypatch):
    order = []

    def noting(name):
        return AsyncMock(side_effect=lambda move, step, event_type, *args, **details: order.append((name, event_type)))

    monkeypatch.setattr(following_module, "related", noting("edge"))
    monkeypatch.setattr(following_module, "acted", noting("activity"))

    await replayed(fake_bus, [alice_follows()], [moved_away(), acknowledged()], [move(5)])

    assert order == [("edge", "requested"), ("activity", "Follow"), ("activity", "Undo"), ("edge", "deleted")]

