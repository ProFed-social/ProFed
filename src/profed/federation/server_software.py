# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from typing import Awaitable, Callable, NoReturn, Optional

from profed.core.message_bus import message_bus
from profed.core.persistence.base_storage import BaseStorage, init_pool
from profed.core.persistence.projections import build_projection
from profed.core.readiness import NotReady
from profed.identity import domain
from profed.topics import known_servers
from profed.topics.unknown_actors_topic import throttled_id
from profed.util import noop


class SoftwareStorage(BaseStorage):
    def __init__(self, pool, schema: str):
        super().__init__(pool)
        self.schema = schema

    async def ensure_schema(self) -> None:
        await self.execute(f"""CREATE UNLOGGED TABLE IF NOT EXISTS
                                   {self.schema}.server_software
                                       (host TEXT PRIMARY KEY,
                                        software TEXT)""")

    async def record(self, host: str, software: Optional[str]) -> None:
        await self.execute(f"""INSERT INTO
                                   {self.schema}.server_software
                                       (host, software)
                               VALUES
                                   ($1, $2)
                               ON CONFLICT (host) DO UPDATE SET
                                   software = EXCLUDED.software""",
                           host,
                           software)

    async def forget(self, host: str) -> None:
        await self.execute(f"""DELETE FROM
                                   {self.schema}.server_software
                               WHERE
                                   host = $1""",
                           host)

    async def known(self, host: str) -> Optional[dict]:
        return await self.fetch_one(f"""SELECT
                                            software
                                        FROM
                                            {self.schema}.server_software
                                        WHERE
                                            host = $1""",
                                    host)


Store = Callable[[], Awaitable[SoftwareStorage]]


def software_storage(schema: str) -> tuple[Callable[[dict], Awaitable[None]], Store]:
    held: dict = {}

    def missing() -> NoReturn:
        raise NotReady(f"{schema} server software storage not initialised")

    async def init(config: dict) -> None:
        held["storage"] = SoftwareStorage(await init_pool(config), schema)

    async def storage() -> SoftwareStorage:
        return held["storage"] if "storage" in held else missing()

    return init, storage


def software_handlers(store: Store) -> dict:
    async def updated(object_id: str, payload: dict) -> None:
        await (await store()).record(object_id, payload.get("software"))

    async def lost(object_id: str, payload: dict) -> None:
        await (await store()).forget(object_id)

    return {"updated": updated, "lost": lost}


def server_software(store: Store) -> tuple:
    async def prepared() -> None:
        await (await store()).ensure_schema()

    return build_projection(topic=known_servers,
                            init=prepared,
                            on_snapshot_item=noop,
                            on_message_type=software_handlers(store))[:2]


async def software_at(store: Store, host: str) -> Optional[str]:
    async def reported() -> None:
        async with message_bus().topic("known_servers").publish() as publish:
            await publish(event_type="discovered",
                          object_id=host,
                          payload={},
                          message_id=throttled_id("known_servers", host))

    async def answered(row: Optional[dict]) -> Optional[str]:
        return row["software"] if row is not None else await reported()

    return ("profed"
            if host == domain() else
            None
            if not host else
            await answered(await (await store()).known(host)))

