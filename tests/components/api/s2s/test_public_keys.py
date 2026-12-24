# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import re
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock

import pytest

from profed.components.api.s2s.inbox import public_keys_projection, public_keys_storage
from profed.components.api.s2s.outbox import signers_projection, signers_storage


def bob():
    return "https://r.example/users/bob"


def fetched():
    return datetime(2026, 12, 24, tzinfo=timezone.utc)


@pytest.fixture
def conn():
    return MagicMock(execute=AsyncMock(), fetch=AsyncMock(return_value=[]), fetchrow=AsyncMock(return_value=None))


@pytest.fixture(params=[(public_keys_projection, public_keys_storage, "s2s_inbox_public_keys", "acct"),
                        (signers_projection, signers_storage, "s2s_outbox_signers", "actor_type")],
                ids=["inbox", "outbox"])
def keys(request, conn, monkeypatch):
    projection, storage, table, own = request.param
    connected = MagicMock(__aenter__=AsyncMock(return_value=conn), __aexit__=AsyncMock(return_value=False))
    monkeypatch.setattr(storage, "_instance", storage._Storage(MagicMock(acquire=MagicMock(return_value=connected))))
    return projection, storage, table, own


def said(call):
    return re.sub(r"\s+", " ", call.args[0]).strip(), list(call.args[1:])


def payload(key):
    return {"acct": "bob@r.example",
            "actor_url": bob(),
            "actor_data": {"type": "Person", "publicKey": key},
            "last_webfinger_at": fetched().isoformat()}


async def test_a_key_is_kept_with_its_address(keys, conn):
    projection, _, table, own = keys

    await projection._discovered("1", payload({"id": f"{bob()}/main-key", "publicKeyPem": "PEM"}))

    sql, arguments = said(conn.execute.await_args)
    assert sql.startswith(f"INSERT INTO api.{table} (actor_url, key_address, {own}, public_key_pem, fetched_at)")
    assert f"SET key_address = EXCLUDED.key_address, {own} = EXCLUDED.{own}, public_key_pem = " in sql
    assert arguments == [bob(),
                         f"{bob()}/main-key",
                         "bob@r.example" if own == "acct" else "Person",
                         "PEM",
                         fetched()]


@pytest.mark.parametrize("key", [None, "https://r.example/key", [], {}, {"publicKeyPem": ["PEM"]}])
async def test_an_actor_without_a_readable_key_is_passed_over(keys, conn, key):
    await keys[0]._discovered("1", payload(key))

    conn.execute.assert_not_awaited()


async def test_the_actor_itself_comes_before_a_key_of_that_address(keys, conn):
    _, storage, table, own = keys
    conn.fetchrow.return_value = {"actor_url": bob()}
    conn.fetch.return_value = [{"actor_url": bob()}]

    assert await (await storage.storage()).signer(bob()) == {"actor_url": bob()}

    sql, arguments = said((conn.fetchrow.await_args_list + conn.fetch.await_args_list)[0])
    assert sql == (f"SELECT actor_url, {own}, public_key_pem, fetched_at FROM api.{table} "
                   "WHERE $1 IN (actor_url, key_address) ORDER BY actor_url = $1 DESC, actor_url LIMIT 1")
    assert arguments == [bob()]


async def test_the_table_knows_the_address_of_a_key(keys, conn):
    _, storage, table, own = keys

    await (await storage.storage()).ensure_schema()

    created, indexed = [said(call)[0] for call in conn.execute.await_args_list]
    assert created.startswith(f"CREATE UNLOGGED TABLE IF NOT EXISTS api.{table} (actor_url TEXT PRIMARY KEY, "
                              f"key_address TEXT NOT NULL, {own} TEXT")
    assert indexed.endswith(f"ON api.{table} (key_address)")

