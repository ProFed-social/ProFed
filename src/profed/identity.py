# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import hashlib
from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse

from profed.core.config import config


def domain() -> str:
    return config().get("web_server", {}).get("domain", "example.com")


def is_local(acct: str) -> bool:
    return acct.endswith("@" + domain())


def acct_from_username(username: str) -> str:
    return f"{username}@{domain()}"


def instance_actor_url() -> str:
    return f"https://{domain()}/actor"


def actor_url_from_username(username: str) -> str:
    return f"https://{domain()}/actors/{username}"


def profile_url_from_username(username: str) -> str:
    return f"https://{domain()}/@{username}"


def username_from_acct(acct: str) -> str:
    return acct.split("@", 1)[0]


def is_local_actor_url(actor_url: str) -> bool:
    return actor_url.startswith(f"https://{domain()}/actors/")


def is_local_url(url: str) -> bool:
    return url.startswith(f"https://{domain()}/")


def username_from_actor_url(actor_url: str) -> str:
    return actor_url.rsplit("/", 1)[-1]


def heuristic_acct(actor_url: str) -> str:
    parsed = urlparse(actor_url)
    return parsed.path.rstrip("/").rsplit("/", 1)[-1] + "@" + parsed.netloc


def account_id(acct: str) -> str:
    return str(int(hashlib.sha256(acct.encode()).hexdigest()[:15], 16))


def account_id_of(actor_url: str, acct: str) -> str:
    return account_id(acct_from_username(username_from_actor_url(actor_url)) if is_local_actor_url(actor_url) else acct)


def status_id_at(moment: datetime, known: str) -> str:
    milliseconds = (moment - datetime(1970, 1, 1, tzinfo=timezone.utc)) // timedelta(milliseconds=1)
    return str(((milliseconds & (2 ** 45 - 1)) << 19) + (int(known) & (2 ** 19 - 1)))


def status_id(emitted_at: datetime, sequence_id: int, *, own: bool) -> str:
    return status_id_at(emitted_at, str((sequence_id << 1) + (1 if own else 0)))

