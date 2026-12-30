# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import importlib
import pkgutil

import pytest

from profed import topics
from profed.topics.account_resolution_topic import request_states
from profed.topics.common import resolution_states


def projections() -> list:
    def handlers(module):
        return getattr(getattr(module, "handle_events", None), "verbs", None)

    def walked():
        for module in pkgutil.walk_packages(importlib.import_module("profed.components").__path__,
                                            "profed.components."):
            found = importlib.import_module(module.name)
            if handlers(found) is not None:
                yield (module.name, found.handle_events.topic, handlers(found))

    return sorted(walked())


def declared() -> dict:
    return {topic["name"]: topic["verbs"]
            for topic in vars(topics).values()
            if isinstance(topic, dict) and "name" in topic and "verbs" in topic}


def with_declared_verbs() -> list:
    return [found for found in projections() if found[1] in declared()]


def resolution_topics() -> set:
    return {"resolution",
            "reactions_resolution",
            "link_preview_resolution",
            "me_link_resolution",
            "known_server_resolution",
            "remote_outbox_resolution"}


def of_the_resolution_area() -> list:
    return [found for found in with_declared_verbs() if found[1] in resolution_topics()]


@pytest.mark.parametrize("module, topic, verbs", with_declared_verbs())
def test_a_projection_handles_only_verbs_its_topic_allows(module, topic, verbs):
    assert verbs <= declared()[topic]


def test_the_resolution_area_and_the_organizations_declare_their_verbs():
    assert set(declared()) == {"resolution",
                               "account_resolution",
                               "reactions_resolution",
                               "link_preview_resolution",
                               "me_link_resolution",
                               "known_server_resolution",
                               "remote_outbox_resolution",
                               "link_previews",
                               "me_links",
                               "known_servers",
                               "organization_actors",
                               "organizations"}


def test_every_component_of_the_resolution_area_is_covered():
    assert {topic for _, topic, _ in with_declared_verbs()} >= {"resolution",
                                                                "account_resolution",
                                                                "reactions_resolution",
                                                                "link_preview_resolution",
                                                                "me_link_resolution",
                                                                "known_server_resolution",
                                                                "remote_outbox_resolution",
                                                                "link_previews",
                                                                "me_links",
                                                                "known_servers"}


@pytest.mark.parametrize("module, topic, verbs", of_the_resolution_area())
def test_a_resolution_projection_records_every_result(module, topic, verbs):
    assert verbs == resolution_states()


def test_every_resolution_topic_has_a_projection_of_its_own():
    assert {topic for _, topic, _ in of_the_resolution_area()} == resolution_topics()


def test_the_account_resolution_projection_records_every_result_of_its_requests():
    verbs = {verbs for _, topic, verbs in with_declared_verbs() if topic == "account_resolution"}

    assert all(request_states() <= found for found in verbs)

