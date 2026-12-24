# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from typing import Optional

from profed.components.api.c2s.shared.bookmarks import storage as bookmarks
from profed.components.api.c2s.shared.known_accounts.service import cached_multiple
from profed.components.api.c2s.shared.statuses import as_objects
from profed.components.api.config import cfg
from profed.identity import is_local_actor_url
from profed.models.mastodon import Account, ReplyPreview, Status, placeholder_account, preview_card


def emoji_reactions(rows: list[dict], default: str) -> list[dict]:
    def named(row: dict) -> str:
        return row["emoji"] or default

    def merged(name: str, group: list[dict]) -> dict:
        return {"name": name,
                "count": sum(row["n_of_reactions"] for row in group),
                "me": any(row["reacted"] for row in group)}

    return sorted((merged(name, [row for row in rows if named(row) == name])
                   for name in dict.fromkeys(map(named, rows))),
                  key=lambda entry: (-entry["count"], entry["name"]))


async def make_statuses(rows: list[dict], viewer: str | None = None) -> list[Status]:
    def members_of(row: dict) -> list[str]:
        return row["content"]["status"].get("profed", {}).get("attributed_to", [])

    def mentioned_in(row: dict) -> list[dict]:
        return row["content"]["status"].get("mentions") or []

    def actor_urls(row: dict) -> list[str]:
        return ([row["actor_url"],
                 row["content"]["actor"],
                 *members_of(row),
                 *(mention["url"] for mention in mentioned_in(row))] +
                ([row["parent_content"]["actor"]] if row.get("parent_content") else []))

    def reply_urls() -> list[str]:
        return list({url for row in rows if (url := row["content"]["status"].get("in_reply_to_id"))})

    def content_urls() -> list[str]:
        return list({row["content"]["url"] for row in rows})

    async def facts(store) -> dict:
        return {"replies": await store.mastodon_ids_for(reply_urls()) if reply_urls() else {},
                "counts": await store.reply_counts(content_urls()),
                "visible_parents": await store.visible_among(reply_urls(), viewer) if reply_urls() else set(),
                "boosts": await store.boost_stats(content_urls(), viewer),
                "reactions": await store.reaction_stats(content_urls(), viewer),
                "breakdown": await store.reaction_breakdown(content_urls(), viewer),
                "marked": await (await bookmarks.storage()).marked(content_urls(), viewer),
                "cards": await store.cards_for(content_urls())}

    def status_of(row: dict, accounts: dict, known: dict) -> Status:
        def account(url: str) -> Account:
            return accounts.get(url) or placeholder_account(url)

        def parent_acct() -> Optional[str]:
            return account(row["parent_content"]["actor"]).acct if row.get("parent_content") else None

        def reply() -> Optional[ReplyPreview]:
            return (ReplyPreview(account=account(row["parent_content"]["actor"]),
                                 content=row["parent_content"]["status"].get("content", ""))
                    if row.get("parent_content") else
                    None)

        def current(mention: dict) -> dict:
            return ({**mention, **accounts[mention["url"]].model_dump(include={"id", "username", "acct"})}
                    if mention["url"] in accounts else
                    mention)

        def credited(author: Account) -> dict:
            return ({"attributed_to": [account(url) for url in members_of(row)]}
                    if author.organization is not None and members_of(row) else
                    {})

        def content() -> Status:
            def built(status: dict, url: str, author: Account, cards: list[dict]) -> Status:
                return Status(**{**status,
                                 "id": str(row["content"]["mastodon_id"]),
                                 "uri": url,
                                 **({"card": cards[0]} if cards else {}),
                                 "profed": {**({"cards": cards} if cards else {}), **credited(author)},
                                 "mentions": [current(mention) for mention in mentioned_in(row)],
                                 "in_reply_to_id": known["replies"].get(status.get("in_reply_to_id")),
                                 "reply_to": reply(),
                                 "replies_count": known["counts"].get(url, 0),
                                 "reblogs_count": known["boosts"].get(url, {}).get("n_of_boosts", 0),
                                 "reblogged": known["boosts"].get(url, {}).get("reblogged", False),
                                 "favourites_count": known["reactions"].get(url, {}).get("n_of_reactions", 0),
                                 "favourited": known["reactions"].get(url, {}).get("reacted", False),
                                 "bookmarked": url in known["marked"],
                                 "pleroma": {"emoji_reactions": emoji_reactions(known["breakdown"].get(url, []),
                                                                                known["default_emoji"]),
                                             "local": is_local_actor_url(row["content"]["actor"]),
                                             "in_reply_to_account_acct": parent_acct(),
                                             "parent_visible": (status["in_reply_to_id"] in known["visible_parents"]
                                                                if status.get("in_reply_to_id") else
                                                                None)}},
                              account=author)

            return built(row["content"]["status"],
                         row["content"]["url"],
                         account(row["content"]["actor"]),
                         [preview_card(entry) for entry in known["cards"].get(row["content"]["url"], [])])

        def wrapper(reblog: Status) -> Status:
            return Status(**{**row["status"],
                             "id": str(row["mastodon_id"]),
                             "reblog": reblog,
                             "reblogs_count": reblog.reblogs_count,
                             "reblogged": reblog.reblogged,
                             "favourites_count": reblog.favourites_count,
                             "favourited": reblog.favourited,
                             "bookmarked": reblog.bookmarked},
                          account=account(row["actor_url"]))

        return wrapper(content()) if row["kind"] == "announce" else content()

    def built(accounts: dict, known: dict) -> list[Status]:
        def with_default(default_emoji: str) -> list[Status]:
            return [status_of(row, accounts, {**known, "default_emoji": default_emoji}) for row in rows]

        return with_default(cfg["default_reaction_emoji"] if any(known["breakdown"].values()) else "")

    return (built(await cached_multiple(list({url for row in rows for url in actor_urls(row)})),
                  await facts(await as_objects.storage()))
            if rows else
            [])

