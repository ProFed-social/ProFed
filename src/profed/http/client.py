# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import httpx
from profed.core.config import config
from profed.http.guard import GuardTransport
from profed.http.cooldown import DEFAULT_INTERVAL, wait_for


class ResponseTooLarge(Exception):
    pass


def _host_interval() -> float:
    return float(config().get("profed", {}).get("http_host_interval", DEFAULT_INTERVAL))


def _passed_on(headers) -> httpx.Headers:
    def describes_the_wire(item) -> bool:
        return item[0].lower() in ("content-encoding", "content-length")

    return httpx.Headers([item for item in headers.multi_items() if not describes_the_wire(item)])


class HttpClient:
    async def request(self,
                      method,
                      url,
                      *,
                      sign=None,
                      raise_for_status=True,
                      follow_redirects=True,
                      max_bytes=None,
                      **kwargs) -> httpx.Response:
        await wait_for(httpx.URL(url).host, _host_interval())

        async def collected(response, limit: int) -> bytes:
            body = bytearray()
            async for chunk in response.aiter_bytes():
                body += chunk
                if len(body) > limit:
                    raise ResponseTooLarge(f"{url}: more than {limit} bytes")
            return bytes(body)

        async def whole(client):
            return await (client.request(method, url, **kwargs) if sign is None else
                          client.send(sign(client.build_request(method, url, **kwargs))))

        async def capped(client, limit: int):
            def prepared(request):
                return request if sign is None else sign(request)

            response = await client.send(prepared(client.build_request(method, url, **kwargs)), stream=True)
            try:
                if raise_for_status:
                    response.raise_for_status()
                return httpx.Response(status_code=response.status_code,
                                      headers=_passed_on(response.headers),
                                      content=await collected(response, limit),
                                      request=response.request,
                                      history=response.history)
            finally:
                await response.aclose()

        async with httpx.AsyncClient(transport=GuardTransport(),
                                     follow_redirects=follow_redirects,
                                     timeout=config().get("profed", {}).get("http_client_timeout")) as client:
            if max_bytes is not None:
                return await capped(client, max_bytes)

            response = await whole(client)
            if raise_for_status:
                response.raise_for_status()
            return response

    async def get(self, url, **kwargs) -> httpx.Response:
        return await self.request("GET", url, **kwargs)

    async def post(self, url, **kwargs) -> httpx.Response:
        return await self.request("POST", url, **kwargs)

    async def head(self, url, **kwargs) -> httpx.Response:
        return await self.request("HEAD", url, **kwargs)

