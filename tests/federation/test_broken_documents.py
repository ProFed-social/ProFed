# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from datetime import datetime, timezone

import pytest

from profed.components.actor_extractor import extract
from profed.federation.references import flatten_references
from profed.http.documents import document_in
from profed.links import with_link_attachments
from profed.models.activity_pub.moving import moving
from profed.models.activity_pub.shapes import actor_shape, shaped
from profed.models.mastodon import Account
from profed.sanitize import no_html_fields, sanitize_document
from profed.topics.incoming_activities_topic import canonical_incoming, is_reaction
from profed.topics.statuses_topic import reaction_event, status_event, undo_event

from _fakes import configured
from _fakes.broken_documents import broken, sent


@pytest.fixture(autouse=True)
def instance():
    with configured({"profed": {"run": ""}, "web_server": {"domain": "profed.example"}}):
        yield


def zoe():
    return "https://a.example/users/zoe"


def alice():
    return "https://profed.example/actors/alice"


def note():
    return {"id": "https://a.example/notes/1",
            "type": "Note",
            "attributedTo": [zoe()],
            "summary": "s",
            "content": "<p>x <a href=\"https://a.example/page\">p</a></p>",
            "contentMap": {"en": "x"},
            "published": "2026-12-24T00:00:00Z",
            "updated": "2026-12-24T01:00:00Z",
            "url": [{"type": "Link", "href": "https://a.example/@zoe/1"}],
            "inReplyTo": "https://a.example/notes/0",
            "sensitive": False,
            "to": ["https://www.w3.org/ns/activitystreams#Public"],
            "cc": [f"{zoe()}/followers", alice()],
            "attachment": [{"type": "Document",
                            "mediaType": "image/png",
                            "url": "https://a.example/i.png",
                            "name": "alt",
                            "width": 1,
                            "height": 2,
                            "icon": {"type": "Image", "url": "https://a.example/t.png"}}],
            "tag": [{"type": "Mention", "href": alice(), "name": "@alice@profed.example"},
                    {"type": "Hashtag", "href": "https://a.example/tags/x", "name": "#x"}]}


def activity(event_type, about, **more):
    return {"id": "https://a.example/activities/1", "type": event_type, "actor": zoe(), "object": about, **more}


def actor():
    return {"id": zoe(),
            "type": "Person",
            "preferredUsername": "zoe",
            "name": "Zoe",
            "summary": "<p>x</p>",
            "url": "https://a.example/@zoe",
            "icon": {"type": "Image", "url": "https://a.example/a.png"},
            "image": {"type": "Image", "url": "https://a.example/b.png"},
            "attachment": [{"type": "PropertyValue", "name": "Web", "value": "https://zoe.example/"}],
            "published": "2020-01-01T00:00:00Z",
            "manuallyApprovesFollowers": False,
            "discoverable": True,
            "resume": {"experience": [{"name": "Dev", "technologies": ["C++"]}], "skills": [{"name": "Python"}]},
            "slogan": "s",
            "parentOrganization": {"id": "https://a.example/users/p", "name": "P"}}


@pytest.mark.parametrize("document", [activity("Create", note()),
                                      activity("Announce", note()),
                                      activity("Announce", "https://a.example/notes/1", to=[alice()]),
                                      activity("Delete", {"id": "https://a.example/notes/1", "type": "Tombstone"}),
                                      activity("EmojiReact", f"{alice()}/notes/1", content="x"),
                                      activity("Undo", activity("Follow", alice())),
                                      activity("Move", zoe(), target="https://b.example/users/zoe")],
                         ids=lambda document: document["type"])
def test_a_broken_activity_is_refused_or_harmless(document):
    def translated(event_type, object_id, received):
        payload = {"username": "alice", "activity": received}
        now = datetime(2026, 12, 24, tzinfo=timezone.utc)
        whole = {"id": object_id, "type": event_type, **received}

        extract.actor_urls(whole)
        extract.accts(whole)
        extract.changed_actors(whole)
        moving(whole)
        is_reaction(event_type, received)

        if event_type in ("Create", "Announce"):
            flattened = flatten_references(received, object_id, event_type, now, None, lambda *reference: None)
            status_event(event_type,
                         object_id,
                         {**payload, "activity": with_link_attachments(flattened)},
                         now,
                         1,
                         own=False)
        elif event_type == "EmojiReact":
            reaction_event(event_type, object_id, payload, now, 1, own=False)
        elif event_type in ("Undo", "Delete"):
            undo_event(event_type, object_id, payload)

    read = 0

    for variant in broken(document):
        try:
            received = canonical_incoming(document_in(sent(variant)))
        except ValueError:
            continue
        if "actor" in received[2]:
            read += 1
            translated(*received)

    assert read > 50


def test_a_broken_actor_is_harmless():
    for variant in broken(actor()):
        found = shaped(document_in(sent(variant)), actor_shape())
        account = Account.from_actor(dict(sanitize_document(found, html_fields=no_html_fields)),
                                     acct="zoe@a.example",
                                     uri=zoe(),
                                     url=zoe())

        assert account.acct == "zoe@a.example"

