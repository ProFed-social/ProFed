# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from profed.federation.local_actors import on_local_actors


def recording(log):
    def build(topic):
        async def handle_events():
            log.append(("events", topic["name"]))

        async def rebuild():
            log.append(("rebuild", topic["name"]))

        def reset_last_seen(sequence_id):
            log.append(("reset", topic["name"], sequence_id))

        return handle_events, rebuild, reset_last_seen

    return build


async def test_persons_and_organizations_are_followed_together():
    log = []
    handle_events, _, _ = on_local_actors(recording(log))

    await handle_events()

    assert sorted(log) == [("events", "organization_actors"), ("events", "person")]


async def test_persons_are_rebuilt_before_organizations():
    log = []
    _, rebuild, _ = on_local_actors(recording(log))

    await rebuild()

    assert log == [("rebuild", "person"), ("rebuild", "organization_actors")]


def test_both_start_from_the_same_place():
    log = []
    _, _, reset_last_seen = on_local_actors(recording(log))

    reset_last_seen(4)

    assert log == [("reset", "person", 4), ("reset", "organization_actors", 4)]

