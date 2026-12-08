# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import gzip
import httpx
import pytest
from unittest.mock import AsyncMock, MagicMock, patch
from profed.http import client as client_module
from profed.http.client import HttpClient, ResponseTooLarge


@pytest.fixture(autouse=True)
def a_config():
    with patch("profed.http.client.config", lambda: {"profed": {}}):
        yield


def _mock_response(status_code=200, json_data=None):
    r = MagicMock()
    r.status_code = status_code
    r.json.return_value = json_data or {}
    r.raise_for_status = MagicMock(
        side_effect=None if status_code < 400 else Exception("HTTP error"))
    return r


@pytest.mark.asyncio
async def test_get_returns_response():
    with patch("profed.http.client.httpx.AsyncClient") as mock:
        mock.return_value.__aenter__.return_value.request = \
            AsyncMock(return_value=_mock_response())
        response = await HttpClient().get("https://example.com/")

    assert response.status_code == 200


@pytest.mark.asyncio
async def test_raises_on_http_error():
     with patch("profed.http.client.httpx.AsyncClient") as mock:
         mock.return_value.__aenter__.return_value.request = \
             AsyncMock(return_value=_mock_response(status_code=404))
         with pytest.raises(Exception):
            await HttpClient().get("https://example.com/")


@pytest.mark.asyncio
async def test_raise_for_status_false_returns_error_response():
     with patch("profed.http.client.httpx.AsyncClient") as mock:
         mock.return_value.__aenter__.return_value.request = \
            AsyncMock(return_value=_mock_response(status_code=404))
         response = await HttpClient().get("https://example.com/", raise_for_status=False)

     assert response.status_code == 404


@pytest.mark.asyncio
async def test_post_passes_method_correctly():
     with patch("profed.http.client.httpx.AsyncClient") as mock:
         request_mock = AsyncMock(return_value=_mock_response())
         mock.return_value.__aenter__.return_value.request = request_mock
         await HttpClient().post("https://example.com/", json={"x": 1})

     assert request_mock.call_args[0][0] == "POST"


@pytest.mark.asyncio
async def test_follows_redirects():
     with patch("profed.http.client.httpx.AsyncClient") as mock_cls:
         mock_cls.return_value.__aenter__.return_value.request = \
             AsyncMock(return_value=_mock_response())
         await HttpClient().get("https://example.com/")

     assert mock_cls.call_args.kwargs.get("follow_redirects") is True


@pytest.mark.asyncio
async def test_sign_function_is_applied_and_sent():
    with patch("profed.http.client.httpx.AsyncClient") as mock:
        client = mock.return_value.__aenter__.return_value
        built = MagicMock()
        client.build_request = MagicMock(return_value=built)
        client.send = AsyncMock(return_value=_mock_response())
        seen = []
        def sign(request):
            seen.append(request)
            return request

        await HttpClient().get("https://example.com/", sign=sign)

    assert seen == [built]
    client.send.assert_awaited_once_with(built)


@pytest.mark.asyncio
async def test_without_sign_uses_request_directly():
    with patch("profed.http.client.httpx.AsyncClient") as mock:
        client = mock.return_value.__aenter__.return_value
        client.request = AsyncMock(return_value=_mock_response())
        client.build_request = MagicMock()
        client.send = AsyncMock()

        await HttpClient().get("https://example.com/")

    client.request.assert_awaited_once()
    client.build_request.assert_not_called()
    client.send.assert_not_called()


@pytest.mark.asyncio
async def test_uses_the_configured_timeout():
    with patch("profed.http.client.httpx.AsyncClient") as mock_cls, \
         patch("profed.http.client.config", return_value={"profed": {"http_client_timeout": 30}}):
        mock_cls.return_value.__aenter__.return_value.request = \
            AsyncMock(return_value=_mock_response())
        await HttpClient().get("https://example.com/")

    assert mock_cls.call_args.kwargs["timeout"] == 30


@pytest.mark.asyncio
async def test_a_request_waits_for_its_host():
    waited = []

    async def _wait_for(host, interval):
        waited.append((host, interval))

    with patch("profed.http.client.httpx.AsyncClient") as mock, \
         patch("profed.http.client.wait_for", _wait_for):
        mock.return_value.__aenter__.return_value.request = AsyncMock(return_value=_mock_response())
        await HttpClient().get("https://a.test/x")

    assert waited[0][0] == "a.test"


def test_the_interval_comes_from_the_configuration():
    with patch("profed.http.client.config", lambda: {"profed": {"http_host_interval": 7}}):
        assert client_module._host_interval() == 7.0


def test_without_a_configured_interval_the_default_applies():
    with patch("profed.http.client.config", lambda: {"profed": {}}):
        assert client_module._host_interval() == client_module.DEFAULT_INTERVAL


def _serving(*responses):
    def transport():
        return httpx.MockTransport(lambda request: served.pop(0))

    served = list(responses)
    return transport


def _quiet(transport):
    async def _wait_for(host, interval):
        return None

    return (patch("profed.http.client.GuardTransport", transport), patch("profed.http.client.wait_for", _wait_for))


@pytest.mark.asyncio
async def test_a_body_within_the_limit_comes_through_whole():
    guard, wait = _quiet(_serving(httpx.Response(200, content=b"x" * 100)))

    with guard, wait:
        response = await HttpClient().get("https://a.test/", max_bytes=1000)

    assert response.content == b"x" * 100


@pytest.mark.asyncio
async def test_a_body_exactly_at_the_limit_comes_through():
    guard, wait = _quiet(_serving(httpx.Response(200, content=b"x" * 1000)))

    with guard, wait:
        response = await HttpClient().get("https://a.test/", max_bytes=1000)

    assert len(response.content) == 1000


@pytest.mark.asyncio
async def test_a_body_over_the_limit_is_refused():
    guard, wait = _quiet(_serving(httpx.Response(200, content=b"x" * 1001)))

    with guard, wait, pytest.raises(ResponseTooLarge):
        await HttpClient().get("https://a.test/", max_bytes=1000)


@pytest.mark.asyncio
async def test_the_refusal_names_the_url_and_the_limit():
    guard, wait = _quiet(_serving(httpx.Response(200, content=b"x" * 2000)))

    with guard, wait, pytest.raises(ResponseTooLarge, match="https://a.test/.*1000"):
        await HttpClient().get("https://a.test/", max_bytes=1000)


@pytest.mark.asyncio
async def test_a_capped_request_keeps_the_headers_it_was_served():
    guard, wait = _quiet(_serving(httpx.Response(200, content=b"x", headers={"ETag": "\"7\""})))

    with guard, wait:
        response = await HttpClient().get("https://a.test/", max_bytes=1000)

    assert response.headers["etag"] == '"7"'


@pytest.mark.asyncio
async def test_the_limit_counts_the_body_we_hold_not_the_bytes_on_the_wire():
    served = httpx.Response(200, content=gzip.compress(b"x" * 10000), headers={"Content-Encoding": "gzip"})
    guard, wait = _quiet(_serving(served))

    with guard, wait, pytest.raises(ResponseTooLarge):
        await HttpClient().get("https://a.test/", max_bytes=1000)


@pytest.mark.asyncio
async def test_a_decoded_body_is_not_handed_on_as_an_encoded_one():
    served = httpx.Response(200, content=gzip.compress(b"x" * 100), headers={"Content-Encoding": "gzip"})
    guard, wait = _quiet(_serving(served))

    with guard, wait:
        response = await HttpClient().get("https://a.test/", max_bytes=1000)

    assert response.content == b"x" * 100
    assert "content-encoding" not in response.headers


@pytest.mark.asyncio
async def test_a_capped_request_checks_the_status_before_the_body():
    guard, wait = _quiet(_serving(httpx.Response(404, content=b"x" * 5000)))

    with guard, wait, pytest.raises(httpx.HTTPStatusError):
        await HttpClient().get("https://a.test/", max_bytes=1000)


@pytest.mark.asyncio
async def test_a_capped_request_can_be_signed():
    signed = []

    def sign(request):
        signed.append(request.url)
        return request

    guard, wait = _quiet(_serving(httpx.Response(200, content=b"x")))

    with guard, wait:
        await HttpClient().get("https://a.test/", max_bytes=1000, sign=sign)

    assert [str(url) for url in signed] == ["https://a.test/"]


@pytest.mark.asyncio
async def test_without_a_limit_nothing_is_streamed():
    with patch("profed.http.client.httpx.AsyncClient") as mock:
        client = mock.return_value.__aenter__.return_value
        client.request = AsyncMock(return_value=_mock_response())
        client.send = AsyncMock()
        await HttpClient().get("https://a.test/")

    client.send.assert_not_awaited()

