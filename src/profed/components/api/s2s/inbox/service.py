# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import logging
from typing import Optional

from pydantic import ValidationError
from profed.core.message_bus import message_bus
from profed.http.signatures import key_id_from_signature_header, verify_request
from profed.identity import is_local_url
from profed.topics.incoming_activities_topic import canonical_incoming, publish_incoming
from profed.topics.unknown_actors_topic import throttled_id
from profed.components.api.s2s.inbox.authority import speaks_for_itself
from profed.components.api.s2s.inbox.storage import storage
from profed.components.api.s2s.inbox.public_keys_storage import storage as public_keys_storage


logger = logging.getLogger(__name__)


async def request_actor(actor_url: str) -> None:
    if not is_local_url(actor_url):
        async with message_bus().topic("unknown_actors").publish() as publish:
            await publish(event_type="discovered_url",
                          object_id=actor_url,
                          payload={},
                          message_id=throttled_id("inbox", actor_url))


async def verified_signer(method: str, path: str, headers: dict, body: bytes) -> Optional[str]:
    address = key_id_from_signature_header({key.lower(): value for key, value in headers.items()}.get("signature", ""))
    if address is None:
        return None

    known = await (await public_keys_storage()).signer(address)
    if known is None:
        logger.warning("inbox: no public key for %s, requesting resolution", address)
        await request_actor(address)
        return None

    if not verify_request(method, path, headers, body, known["public_key_pem"]):
        logger.warning("inbox: signature of %s does not match the stored key", address)
        await request_actor(known["actor_url"])
        return None

    return known["actor_url"]


async def accept_inbox_activity(username: str, activity: dict, signer: str) -> bool:
    inbox_users = await storage()

    if not await inbox_users.exists(username):
        return False

    try:
        event_type, object_id, canonical = canonical_incoming(activity)
    except ValidationError as error:
        raise ValueError("Malformed ActivityPub activity") from error

    if speaks_for_itself(signer, event_type, object_id, canonical):
        await publish_incoming(event_type, object_id, username, canonical)
    else:
        logger.info("inbox: discarding %s %s, signed by %s", event_type, object_id, signer)

    return True

