# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import base64
import hashlib
import json
import logging
import uuid
from typing import Optional
from urllib.parse import urlparse, urlunparse
from authlib.jose import JsonWebKey, jwt
from profed.core.message_bus import message_bus
from profed.core.persistence.projections import build_projection, with_event_type
from profed.http.client import HttpClient
from profed.topics import oidc_provider


logger = logging.getLogger(__name__)

FIELDS = {"configuration_fetched": "configuration", "keys_fetched": "keys"}

providers: dict[str, dict] = {}


async def forget_providers() -> None:
    providers.clear()


def learn(issuer: str, verb: str, document: dict) -> None:
    providers[issuer] = {**providers.get(issuer, {}), FIELDS[verb]: document}


async def learned(event_type: str, object_id: str, payload: dict) -> None:
    learn(object_id, event_type, payload)


async def learned_snapshot(item: dict) -> None:
    providers[item["issuer"]] = {field: item[field] for field in FIELDS.values() if item.get(field) is not None}


handle_events, rebuild, reset_last_seen = build_projection(topic=oidc_provider,
                                                           init=forget_providers,
                                                           on_snapshot_item=learned_snapshot,
                                                           on_message_type={verb: learned for verb in FIELDS},
                                                           event_handler_signature=with_event_type)


def known(issuer: str, verb: str) -> Optional[dict]:
    return providers.get(issuer, {}).get(FIELDS[verb])


def digest(document: Optional[dict]) -> str:
    return "none" if document is None else hashlib.sha256(json.dumps(document, sort_keys=True).encode()).hexdigest()


def change_id(issuer: str, verb: str, previous: Optional[dict], document: dict) -> uuid.UUID:
    return uuid.uuid5(uuid.NAMESPACE_URL, f"{issuer}#{verb}#{digest(previous)}#{digest(document)}")


async def fetched(issuer: str, verb: str, url: str) -> dict:
    document = (await HttpClient().get(url)).json()
    previous = known(issuer, verb)

    if oidc_provider["validate"](verb, document) is None:
        raise ValueError(f"the identity provider sent a broken document from {url}")

    if document != previous:
        async with message_bus().topic("oidc_provider").publish() as publish:
            await publish(event_type=verb,
                          object_id=issuer,
                          payload=document,
                          message_id=change_id(issuer, verb, previous, document))
        learn(issuer, verb, document)

    return document


def discovery_url(issuer: str) -> str:
    parsed = urlparse(issuer)
    return urlunparse((parsed.scheme, parsed.netloc, "/.well-known/openid-configuration", "", "", ""))


async def configuration(issuer: str) -> dict:
    current = known(issuer, "configuration_fetched")

    return current if current is not None else await fetched(issuer, "configuration_fetched", discovery_url(issuer))


def key_id(token: str) -> Optional[str]:
    header = token.split(".")[0]
    return json.loads(base64.urlsafe_b64decode(header + "=" * (-len(header) % 4))).get("kid")


async def keys_for(issuer: str, kid: Optional[str]) -> dict:
    current = known(issuer, "keys_fetched")

    return (current
            if current is not None and any(key.get("kid") == kid for key in current["keys"]) else
            await fetched(issuer, "keys_fetched", (await configuration(issuer))["jwks_uri"]))


async def claims_of(issuer: str, audience: str, token: str) -> Optional[dict]:
    try:
        expected = await configuration(issuer)
        claims = jwt.decode(token,
                            JsonWebKey.import_key_set(await keys_for(issuer, key_id(token))),
                            claims_options={"iss": {"essential": True, "value": expected["issuer"]},
                                            "aud": {"essential": True, "value": audience}})
        claims.validate()
        return dict(claims)
    except Exception:
        logger.warning("the identity provider's token was refused", exc_info=True)
        return None

