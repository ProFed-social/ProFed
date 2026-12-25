# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import httpx
import pytest

from profed.components.client.posting import failed


def refused():
    return [{"type": "missing", "loc": ["body", "file"], "msg": "Field required"}]


@pytest.mark.parametrize("response, shown", [(httpx.Response(422, json={"detail": "invalid_image"}),
                                              "That picture cannot be read."),
                                             (httpx.Response(422, json={"detail": "invalid_recording"}),
                                              "That recording may carry a GPS position that cannot be taken out. "
                                              "Tick the box to send it as it is."),
                                             (httpx.Response(422, json={"detail": "file_too_large"}),
                                              "That file is too large."),
                                             (httpx.Response(422, json={"detail": "something_new"}),
                                              "Sending failed. Please try again."),
                                             (httpx.Response(422, json={"detail": refused()}),
                                              "Sending failed. Please try again."),
                                             (httpx.Response(422, json={}),
                                              "Sending failed. Please try again."),
                                             (httpx.Response(422, json=refused()),
                                              "Sending failed. Please try again."),
                                             (httpx.Response(502, text="<html>"),
                                              "Sending failed. Please try again.")])
def test_a_refusal_is_put_into_words(response, shown):
    error = failed(response)

    assert (error.status_code, error.detail) == (response.status_code, shown)

