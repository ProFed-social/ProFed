# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import uuid
from typing import Optional, Dict
from profed.core.message_bus.source_key import source_key
from profed.topics.common import AccountResolutionEvent, resolution_states, validate_payload, validate_verb


def request_states() -> set:
    def named(state) -> str:
        return state if state == "attempting" else f"request_{state}"

    return {named(state) for state in resolution_states()}


def process_states() -> set:
    return {"resolved", "unresolved"}


def account_resolution_states() -> set:
    return request_states() | process_states()


def request_id(source: str, sequence_id: int, kind: str, ordinal: int, attempt: int, state: str) -> uuid.UUID:
    return uuid.uuid5(uuid.NAMESPACE_URL, f"{source}#{sequence_id}#{kind}#{ordinal}#{attempt}#{state}")


def process_id(source: str, sequence_id: int) -> uuid.UUID:
    return source_key(source).message_id(sequence_id)


def validate_account_resolution_event(event_type: str, payload: Dict) -> Optional[Dict]:
    return (validate_payload(AccountResolutionEvent, payload, "account_resolution")
            if validate_verb(event_type, account_resolution_states(), "account_resolution") else
            None)


def validate_account_resolution_snapshot_item(item) -> Optional[Dict]:
    return validate_payload(AccountResolutionEvent, item, "account_resolution")


topic = {"name": "account_resolution",
         "verbs": account_resolution_states(),
         "validate": validate_account_resolution_event,
         "snapshot_validate": validate_account_resolution_snapshot_item}

