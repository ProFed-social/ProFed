# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import pytest
from unittest.mock import AsyncMock, patch
from datetime import datetime, timezone
from _fakes import configured
from profed.components.api.c2s.shared.statuses import hidden, service
from profed.models.mastodon import Account
from profed.models.organization_facts import OrganizationFacts


def _row(status, actor="https://x/actors/alice", url="https://x/notes/5"):
    return {"actor_url": actor,
            "kind": "content",
            "mastodon_id": status.get("id"),
            "status": status,
            "content": {"status": status, "actor": actor, "url": url, "mastodon_id": status.get("id")}}


def _store(**kwargs):
    return AsyncMock(**{"reply_counts": AsyncMock(return_value={}),
                        "visible_among": AsyncMock(return_value=set()),
                        "boost_stats": AsyncMock(return_value={}),
                        "reaction_stats": AsyncMock(return_value={}),
                        "reaction_breakdown": AsyncMock(return_value={}),
                        "cards_for": AsyncMock(return_value={}),
                        **kwargs})


def _patches(store):
    return (patch("profed.components.api.c2s.shared.statuses.service.cached_multiple",
                  AsyncMock(return_value={})),
            patch("profed.components.api.c2s.shared.statuses.as_objects.storage",
                  AsyncMock(return_value=store)))


@pytest.mark.asyncio
async def test_a_status_is_known_by_the_id_of_its_object(fake_bus):
    cached, storage = _patches(_store())

    with cached, storage:
        result = await service.make_statuses([_row({"id": "5", "uri": "https://x/actors/alice#create/1"})])

    assert result[0].uri == "https://x/notes/5"


@pytest.mark.asyncio
async def test_make_statuses_resolves_in_reply_to_id_to_the_parent_mastodon_id(fake_bus):
    row = _row({"id": "5", "in_reply_to_id": "https://x/notes/1"})
    store = _store(mastodon_ids_for=AsyncMock(return_value={"https://x/notes/1": "99"}))
    cached, storage = _patches(store)

    with cached, storage:
        result = await service.make_statuses([row])

    assert result[0].in_reply_to_id == "99"
    store.mastodon_ids_for.assert_awaited_once_with(["https://x/notes/1"])


@pytest.mark.asyncio
async def test_make_statuses_leaves_in_reply_to_id_none_when_the_parent_is_unknown(fake_bus):
    row = _row({"id": "5", "in_reply_to_id": "https://x/unknown"})
    store = _store(mastodon_ids_for=AsyncMock(return_value={}))
    cached, storage = _patches(store)

    with cached, storage:
        result = await service.make_statuses([row])

    assert result[0].in_reply_to_id is None


@pytest.mark.asyncio
async def test_make_statuses_skips_the_lookup_for_a_top_level_post(fake_bus):
    row = _row({"id": "5", "in_reply_to_id": None})
    store = _store(mastodon_ids_for=AsyncMock(return_value={}))
    cached, storage = _patches(store)

    with cached, storage:
        result = await service.make_statuses([row])

    assert result[0].in_reply_to_id is None
    store.mastodon_ids_for.assert_not_awaited()


@pytest.mark.asyncio
async def test_a_status_counts_its_replies(fake_bus):
    store = _store(reply_counts=AsyncMock(return_value={"https://x/notes/5": 4}))
    cached, storage = _patches(store)

    with cached, storage:
        result = await service.make_statuses([_row({"id": "5"})])

    assert result[0].replies_count == 4
    store.reply_counts.assert_awaited_once_with(["https://x/notes/5"])


@pytest.mark.asyncio
async def test_a_status_nobody_answered_has_no_replies(fake_bus):
    cached, storage = _patches(_store())

    with cached, storage:
        result = await service.make_statuses([_row({"id": "5"})])

    assert result[0].replies_count == 0


@pytest.mark.asyncio
async def test_a_reply_whose_parent_the_viewer_sees_says_so(fake_bus):
    row = _row({"id": "5", "in_reply_to_id": "https://x/notes/1"})
    store = _store(mastodon_ids_for=AsyncMock(return_value={"https://x/notes/1": "99"}),
                   visible_among=AsyncMock(return_value={"https://x/notes/1"}))
    cached, storage = _patches(store)

    with cached, storage:
        result = await service.make_statuses([row], "https://x/actors/me")

    assert result[0].pleroma["parent_visible"] is True
    store.visible_among.assert_awaited_once_with(["https://x/notes/1"], "https://x/actors/me")


@pytest.mark.asyncio
async def test_a_reply_whose_parent_is_unknown_or_hidden_says_so(fake_bus):
    row = _row({"id": "5", "in_reply_to_id": "https://x/unknown"})
    store = _store(mastodon_ids_for=AsyncMock(return_value={}))
    cached, storage = _patches(store)

    with cached, storage:
        result = await service.make_statuses([row])

    assert result[0].in_reply_to_id is None
    assert result[0].pleroma["parent_visible"] is False


@pytest.mark.asyncio
async def test_a_top_level_post_has_no_parent_to_be_visible(fake_bus):
    store = _store(mastodon_ids_for=AsyncMock(return_value={}))
    cached, storage = _patches(store)

    with cached, storage:
        result = await service.make_statuses([_row({"id": "5", "in_reply_to_id": None})])

    assert result[0].pleroma["parent_visible"] is None
    store.visible_among.assert_not_awaited()


@pytest.mark.asyncio
async def test_make_statuses_builds_a_reply_preview_from_the_parent_content(fake_bus):
    row = {**_row({"id": "5"}),
           "parent_content": {"status": {"content": "<p>original</p>"},
                              "actor": "https://x/actors/bob"}}
    store = _store(mastodon_ids_for=AsyncMock(return_value={}))
    cached, storage = _patches(store)

    with cached, storage:
        result = await service.make_statuses([row])

    assert result[0].reply_to is not None
    assert result[0].reply_to.content == "<p>original</p>"
    assert result[0].reply_to.account.url == "https://x/actors/bob"


@pytest.mark.asyncio
async def test_make_statuses_leaves_reply_to_none_without_parent_content(fake_bus):
    store = _store(mastodon_ids_for=AsyncMock(return_value={}))
    cached, storage = _patches(store)

    with cached, storage:
        result = await service.make_statuses([_row({"id": "5"})])

    assert result[0].reply_to is None


@pytest.mark.asyncio
async def test_make_statuses_reads_the_boost_count_for_the_content_url(fake_bus):
    store = _store(mastodon_ids_for=AsyncMock(return_value={}),
                   boost_stats=AsyncMock(return_value={"https://x/notes/5": {"n_of_boosts": 3,
                                                                             "reblogged": False}}))
    cached, storage = _patches(store)

    with cached, storage:
        result = await service.make_statuses([_row({"id": "5"})])

    assert result[0].reblogs_count == 3
    store.boost_stats.assert_awaited_once_with(["https://x/notes/5"], None)


@pytest.mark.asyncio
async def test_make_statuses_marks_the_viewers_own_boost(fake_bus):
    store = _store(mastodon_ids_for=AsyncMock(return_value={}),
                   boost_stats=AsyncMock(return_value={"https://x/notes/5": {"n_of_boosts": 1,
                                                                             "reblogged": True}}))
    cached, storage = _patches(store)

    with cached, storage:
        result = await service.make_statuses([_row({"id": "5"})], "https://x/actors/me")

    assert result[0].reblogged is True
    store.boost_stats.assert_awaited_once_with(["https://x/notes/5"], "https://x/actors/me")


@pytest.mark.asyncio
async def test_make_statuses_counts_an_unknown_content_url_as_zero(fake_bus):
    store = _store(mastodon_ids_for=AsyncMock(return_value={}), boost_stats=AsyncMock(return_value={}))
    cached, storage = _patches(store)

    with cached, storage:
        result = await service.make_statuses([_row({"id": "5"})])

    assert result[0].reblogs_count == 0
    assert result[0].reblogged is False


@pytest.mark.asyncio
async def test_a_boost_wrapper_repeats_the_counts_of_the_boosted_status(fake_bus):
    row = {**_row({"id": "9"}), "kind": "announce", "status": {"id": "9"}}
    store = _store(mastodon_ids_for=AsyncMock(return_value={}),
                   boost_stats=AsyncMock(return_value={"https://x/notes/5": {"n_of_boosts": 2,
                                                                             "reblogged": True}}))
    cached, storage = _patches(store)

    with cached, storage:
        result = await service.make_statuses([row], "https://x/actors/me")

    assert result[0].reblog.reblogs_count == 2
    assert result[0].reblogs_count == 2
    assert result[0].reblogged is True


@pytest.mark.asyncio
async def test_make_statuses_reads_the_reaction_count_for_the_content_url(fake_bus):
    store = _store(mastodon_ids_for=AsyncMock(return_value={}),
                   reaction_stats=AsyncMock(return_value={"https://x/notes/5": {"n_of_reactions": 8,
                                                                                "reacted": False}}))
    cached, storage = _patches(store)

    with cached, storage:
        result = await service.make_statuses([_row({"id": "5"})])

    assert result[0].favourites_count == 8
    assert result[0].favourited is False
    store.reaction_stats.assert_awaited_once_with(["https://x/notes/5"], None)


@pytest.mark.asyncio
async def test_make_statuses_marks_the_viewers_own_reaction(fake_bus):
    store = _store(mastodon_ids_for=AsyncMock(return_value={}),
                   reaction_stats=AsyncMock(return_value={"https://x/notes/5": {"n_of_reactions": 1,
                                                                                "reacted": True}}))
    cached, storage = _patches(store)

    with cached, storage:
        result = await service.make_statuses([_row({"id": "5"})], "https://x/actors/me")

    assert result[0].favourited is True
    store.reaction_stats.assert_awaited_once_with(["https://x/notes/5"], "https://x/actors/me")


@pytest.mark.asyncio
async def test_a_boost_wrapper_repeats_the_reaction_counts(fake_bus):
    row = {**_row({"id": "9"}), "kind": "announce", "status": {"id": "9"}}
    store = _store(mastodon_ids_for=AsyncMock(return_value={}),
                   reaction_stats=AsyncMock(return_value={"https://x/notes/5": {"n_of_reactions": 4,
                                                                                "reacted": True}}))
    cached, storage = _patches(store)

    with cached, storage:
        result = await service.make_statuses([row], "https://x/actors/me")

    assert result[0].reblog.favourites_count == 4
    assert result[0].favourites_count == 4
    assert result[0].favourited is True


def _counted(emoji, count, reacted=False):
    return {"object_url": "https://x/notes/5", "emoji": emoji, "n_of_reactions": count, "reacted": reacted}


def test_emoji_reactions_are_sorted_by_count_then_by_emoji(fake_bus):
    result = service.emoji_reactions([_counted("🐶", 1), _counted("🎉", 3), _counted("🍀", 1)], "❤️")

    assert [entry["name"] for entry in result] == ["🎉", "🍀", "🐶"]


def test_an_emojiless_reaction_is_counted_as_the_default_emoji(fake_bus):
    result = service.emoji_reactions([_counted("", 2)], "❤️")

    assert result == [{"name": "❤️", "count": 2, "me": False}]


def test_an_emojiless_reaction_is_merged_into_an_explicit_default(fake_bus):
    result = service.emoji_reactions([_counted("", 2), _counted("❤️", 3, reacted=True)], "❤️")

    assert result == [{"name": "❤️", "count": 5, "me": True}]


def test_the_own_flag_survives_the_merge_from_either_side(fake_bus):
    result = service.emoji_reactions([_counted("", 1, reacted=True), _counted("❤️", 1)], "❤️")

    assert result[0]["me"] is True


@pytest.mark.asyncio
async def test_make_statuses_carries_the_breakdown_under_pleroma(fake_bus):
    store = _store(mastodon_ids_for=AsyncMock(return_value={}),
                   reaction_breakdown=AsyncMock(return_value={"https://x/notes/5": [_counted("🎉", 2, True)]}))
    cached, storage = _patches(store)

    with cached, storage, configured({"profed": {"run": "api"}, "api": {"default_reaction_emoji": "❤️"}}):
        result = await service.make_statuses([_row({"id": "5"})], "https://x/actors/me")

    assert result[0].pleroma["emoji_reactions"] == [{"name": "🎉", "count": 2, "me": True}]


@pytest.mark.asyncio
async def test_a_status_without_reactions_carries_an_empty_breakdown(fake_bus):
    cached, storage = _patches(_store(mastodon_ids_for=AsyncMock(return_value={})))

    with cached, storage:
        result = await service.make_statuses([_row({"id": "5"})])

    assert result[0].pleroma["emoji_reactions"] == []


@pytest.mark.asyncio
async def test_a_local_status_is_marked_as_local(fake_bus):
    cached, storage = _patches(_store(mastodon_ids_for=AsyncMock(return_value={})))

    with cached, storage, patch.object(service, "is_local_actor_url", lambda url: True):
        result = await service.make_statuses([_row({"id": "5"})])

    assert result[0].pleroma["local"] is True


@pytest.mark.asyncio
async def test_a_remote_status_is_not_marked_as_local(fake_bus):
    cached, storage = _patches(_store(mastodon_ids_for=AsyncMock(return_value={})))

    with cached, storage, patch.object(service, "is_local_actor_url", lambda url: False):
        result = await service.make_statuses([_row({"id": "5"})])

    assert result[0].pleroma["local"] is False


@pytest.mark.asyncio
async def test_a_top_level_post_has_no_replied_acct(fake_bus):
    cached, storage = _patches(_store(mastodon_ids_for=AsyncMock(return_value={})))

    with cached, storage, patch.object(service, "is_local_actor_url", lambda url: True):
        result = await service.make_statuses([_row({"id": "5"})])

    assert result[0].pleroma["in_reply_to_account_acct"] is None


@pytest.mark.asyncio
async def test_a_reply_carries_the_acct_of_the_replied_account(fake_bus):
    row = {**_row({"id": "5"}),
           "parent_content": {"status": {"content": "<p>original</p>"},
                              "actor": "https://x/actors/bob"}}
    cached, storage = _patches(_store(mastodon_ids_for=AsyncMock(return_value={})))

    with cached, storage, patch.object(service, "is_local_actor_url", lambda url: True):
        result = await service.make_statuses([row])

    assert result[0].pleroma["in_reply_to_account_acct"] == result[0].reply_to.account.acct


@pytest.mark.asyncio
async def test_a_stale_id_in_the_stored_status_is_overruled_by_the_column(fake_bus):
    row = _row({"id": "424242"})
    row["content"]["mastodon_id"] = "999"
    row["mastodon_id"] = "999"
    cached, storage = _patches(_store(mastodon_ids_for=AsyncMock(return_value={})))

    with cached, storage, patch.object(service, "is_local_actor_url", lambda url: True):
        result = await service.make_statuses([row])

    assert result[0].id == "999"


@pytest.mark.asyncio
async def test_a_boost_keeps_the_announce_id_outside_and_the_content_id_inside(fake_bus):
    note = {"id": "1", "content": "<p>hi</p>"}
    row = {"actor_url": "https://x/actors/carol",
           "kind": "announce",
           "mastodon_id": "500",
           "status": {"id": "stale", "content": ""},
           "content": {"status": note, "actor": "https://x/actors/bob",
                       "url": "https://x/notes/5", "mastodon_id": "424242"}}
    cached, storage = _patches(_store(mastodon_ids_for=AsyncMock(return_value={})))

    with cached, storage, patch.object(service, "is_local_actor_url", lambda url: True):
        result = await service.make_statuses([row])

    assert result[0].id == "500"
    assert result[0].reblog.id == "424242"


@pytest.mark.asyncio
async def test_reading_statuses_publishes_nothing(fake_bus):
    rows = [_row({"id": "1"}, url="https://remote.example/notes/5"),
            _row({"id": "2"}, url="https://remote.example/notes/6")]
    cached, storage = _patches(_store(mastodon_ids_for=AsyncMock(return_value={})))

    with cached, storage:
        await service.make_statuses(rows)

    assert fake_bus.published_topics() == []


@pytest.mark.asyncio
async def test_a_bookmarked_status_says_so(fake_bus, no_bookmarks):
    no_bookmarks.marked = AsyncMock(return_value={"https://x/notes/5"})
    cached, storage = _patches(_store(mastodon_ids_for=AsyncMock(return_value={})))

    with cached, storage:
        result = await service.make_statuses([_row({"id": "1"})])

    assert result[0].bookmarked is True


@pytest.mark.asyncio
async def test_a_status_nobody_marked_is_not_bookmarked(fake_bus, no_bookmarks):
    cached, storage = _patches(_store(mastodon_ids_for=AsyncMock(return_value={})))

    with cached, storage:
        result = await service.make_statuses([_row({"id": "1"})])

    assert result[0].bookmarked is False


@pytest.mark.asyncio
async def test_a_boost_of_a_bookmarked_status_says_so_on_both(fake_bus, no_bookmarks):
    no_bookmarks.marked = AsyncMock(return_value={"https://x/notes/5"})
    boost = {**_row({"id": "1"}), "kind": "announce", "mastodon_id": 500, "status": {"id": "500"}}
    cached, storage = _patches(_store(mastodon_ids_for=AsyncMock(return_value={})))

    with cached, storage:
        result = await service.make_statuses([boost])

    assert result[0].bookmarked is True
    assert result[0].reblog.bookmarked is True


@pytest.mark.asyncio
async def test_a_status_carries_the_card_of_its_link(fake_bus):
    card = {"version": "1.0", "type": "link", "url": "https://news.test/a", "title": "Titel"}
    store = _store(mastodon_ids_for=AsyncMock(return_value={}),
                   cards_for=AsyncMock(return_value={"https://x/notes/5": [card]}))
    cached, storage = _patches(store)

    with cached, storage, configured({"profed": {"run": "api"}, "api": {"default_reaction_emoji": "❤️"}}):
        result = await service.make_statuses([_row({"id": "5"})])

    assert result[0].card is not None
    assert (result[0].card["title"], result[0].card["url"]) == ("Titel", "https://news.test/a")


@pytest.mark.asyncio
async def test_every_link_of_a_status_carries_its_own_card(fake_bus):
    cards = [{"version": "1.0", "type": "link", "url": "https://news.test/a", "title": "A"},
             {"version": "1.0", "type": "link", "url": "https://news.test/b", "title": "B"}]
    store = _store(mastodon_ids_for=AsyncMock(return_value={}),
                   cards_for=AsyncMock(return_value={"https://x/notes/5": cards}))
    cached, storage = _patches(store)

    with cached, storage, configured({"profed": {"run": "api"}, "api": {"default_reaction_emoji": "❤️"}}):
        result = await service.make_statuses([_row({"id": "5"})])

    assert [entry["title"] for entry in result[0].profed["cards"]] == ["A", "B"]


@pytest.mark.asyncio
async def test_the_mastodon_card_is_the_one_of_the_first_link(fake_bus):
    cards = [{"version": "1.0", "type": "link", "url": "https://news.test/a", "title": "A"},
             {"version": "1.0", "type": "link", "url": "https://news.test/b", "title": "B"}]
    store = _store(mastodon_ids_for=AsyncMock(return_value={}),
                   cards_for=AsyncMock(return_value={"https://x/notes/5": cards}))
    cached, storage = _patches(store)

    with cached, storage, configured({"profed": {"run": "api"}, "api": {"default_reaction_emoji": "❤️"}}):
        result = await service.make_statuses([_row({"id": "5"})])

    assert result[0].card["title"] == "A"


@pytest.mark.asyncio
async def test_a_status_without_a_card_carries_none(fake_bus):
    cached, storage = _patches(_store(mastodon_ids_for=AsyncMock(return_value={})))

    with cached, storage, configured({"profed": {"run": "api"}, "api": {"default_reaction_emoji": "❤️"}}):
        result = await service.make_statuses([_row({"id": "5"})])

    assert result[0].card is None
    assert result[0].profed == {}


@pytest.mark.asyncio
async def test_the_cards_are_asked_for_once_for_every_content_url(fake_bus):
    store = _store(mastodon_ids_for=AsyncMock(return_value={}))
    cached, storage = _patches(store)

    with cached, storage, configured({"profed": {"run": "api"}, "api": {"default_reaction_emoji": "❤️"}}):
        await service.make_statuses([_row({"id": "5"}), _row({"id": "6"}, url="https://x/notes/6")])

    assert sorted(store.cards_for.await_args.args[0]) == ["https://x/notes/5", "https://x/notes/6"]


@pytest.mark.asyncio
async def test_make_statuses_dates_a_placeholder_from_the_stored_timestamp(fake_bus):
    rows = hidden.as_rows([{"mastodon_id": "4711",
                            "url": "https://x/notes/9",
                            "emitted_at": datetime(2026, 10, 1, 12, 0, tzinfo=timezone.utc),
                            "in_reply_to": "https://x/notes/1"}])
    store = _store(mastodon_ids_for=AsyncMock(return_value={}))
    cached, storage = _patches(store)

    with cached, storage:
        result = await service.make_statuses(rows)

    assert result[0].created_at == "2026-10-01T12:00:00+00:00"
    assert result[0].content == hidden.HIDDEN_CONTENT


def present(value):
    assert value is not None
    return value


def organization_account(url="https://x/actors/amce_"):
    return Account(id="7", username="amce_", acct="amce_", display_name="AMCE", url=url,
                   organization=OrganizationFacts())


def person_account(url="https://x/actors/alice", name="Alice Example"):
    return Account(id="8", username=url.rsplit("/", 1)[-1], acct=url.rsplit("/", 1)[-1], display_name=name, url=url)


def credited_row(members=("https://x/actors/alice",)):
    return _row({"id": "5", "profed": {"attributed_to": list(members)}}, actor="https://x/actors/amce_")


async def made(rows, accounts, store=None):
    lookup = AsyncMock(return_value=accounts)
    with (patch("profed.components.api.c2s.shared.statuses.service.cached_multiple", lookup),
          patch("profed.components.api.c2s.shared.statuses.as_objects.storage",
                AsyncMock(return_value=store or _store(mastodon_ids_for=AsyncMock(return_value={}))))):
        return await service.make_statuses(rows), lookup


@pytest.mark.asyncio
async def test_a_post_for_an_organization_names_the_member_who_wrote_it(fake_bus):
    [status], _ = await made([credited_row()], {"https://x/actors/amce_": organization_account(),
                                                "https://x/actors/alice": person_account()})

    assert [account.display_name for account in status.profed["attributed_to"]] == ["Alice Example"]


@pytest.mark.asyncio
async def test_the_member_is_looked_up_with_the_authors(fake_bus):
    _, lookup = await made([credited_row()], {})

    [(urls,)] = [call.args for call in lookup.await_args_list]

    assert "https://x/actors/alice" in urls


@pytest.mark.asyncio
async def test_a_member_not_known_yet_is_named_from_the_address(fake_bus):
    [status], _ = await made([credited_row()], {"https://x/actors/amce_": organization_account()})

    assert [account.username for account in status.profed["attributed_to"]] == ["alice"]


@pytest.mark.parametrize("author", [person_account("https://x/actors/amce_", "Not an organization"), None])
@pytest.mark.asyncio
async def test_only_an_organization_names_who_wrote_for_it(fake_bus, author):
    [status], _ = await made([credited_row()], {"https://x/actors/alice": person_account(),
                                                **({"https://x/actors/amce_": author} if author else {})})

    assert "attributed_to" not in status.profed


@pytest.mark.asyncio
async def test_a_post_without_members_has_none_to_name(fake_bus):
    [status], _ = await made([_row({"id": "5"}, actor="https://x/actors/amce_")],
                             {"https://x/actors/amce_": organization_account()})

    assert status.profed == {}


@pytest.mark.asyncio
async def test_the_member_and_the_link_cards_go_together(fake_bus):
    card = {"version": "1.0", "type": "link", "url": "https://news.test/a", "title": "A"}
    store = _store(mastodon_ids_for=AsyncMock(return_value={}),
                   cards_for=AsyncMock(return_value={"https://x/notes/5": [card]}))

    [status], _ = await made([credited_row()],
                             {"https://x/actors/amce_": organization_account(),
                              "https://x/actors/alice": person_account()},
                             store)

    assert (sorted(status.profed), present(status.card)["title"]) == (["attributed_to", "cards"], "A")


@pytest.mark.asyncio
async def test_a_boosted_post_keeps_its_member_inside(fake_bus):
    inner = credited_row()
    row = {**inner, "kind": "announce", "actor_url": "https://y/actors/bob", "mastodon_id": "6", "status": {"id": "6"}}

    [status], _ = await made([row], {"https://x/actors/amce_": organization_account(),
                                     "https://x/actors/alice": person_account()})

    assert ([account.display_name for account in present(status.reblog).profed["attributed_to"]], status.profed) == (
        ["Alice Example"], {})


def mention(url="https://x/users/17", **named):
    return {"id": "1", "username": "old", "acct": "old@x", "url": url, **named}


async def mentions_of(row, accounts):
    with (patch("profed.components.api.c2s.shared.statuses.service.cached_multiple", AsyncMock(return_value=accounts)),
          patch("profed.components.api.c2s.shared.statuses.as_objects.storage", AsyncMock(return_value=_store())),
          patch("profed.components.api.c2s.shared.statuses.service.bookmarks.storage",
                AsyncMock(return_value=AsyncMock(marked=AsyncMock(return_value=set()))))):
        return (await service.make_statuses([row]))[0].mentions


def renamed():
    return Account.from_actor({"type": "Person"},
                              acct="new@x",
                              uri="https://x/users/17",
                              url="https://x/@new").model_copy(update={"id": "42"})


async def test_a_mention_names_the_current_handle_and_the_known_account(fake_bus):
    row = _row({"id": "5", "mentions": [mention()]})

    assert await mentions_of(row, {"https://x/users/17": renamed()}) == [{"id": "42",
                                                                          "username": "new",
                                                                          "acct": "new@x",
                                                                          "url": "https://x/users/17"}]


async def test_a_mention_of_an_unknown_account_stays_as_it_was_written(fake_bus):
    assert await mentions_of(_row({"id": "5", "mentions": [mention()]}), {}) == [mention()]


async def test_the_mentioned_accounts_are_looked_up(fake_bus):
    looked_up = AsyncMock(return_value={})
    with (patch("profed.components.api.c2s.shared.statuses.service.cached_multiple", looked_up),
          patch("profed.components.api.c2s.shared.statuses.as_objects.storage", AsyncMock(return_value=_store())),
          patch("profed.components.api.c2s.shared.statuses.service.bookmarks.storage",
                AsyncMock(return_value=AsyncMock(marked=AsyncMock(return_value=set()))))):
        await service.make_statuses([_row({"id": "5", "mentions": [mention()]})])

    [asked] = looked_up.await_args_list
    assert set(asked.args[0]) == {"https://x/actors/alice", "https://x/users/17"}

