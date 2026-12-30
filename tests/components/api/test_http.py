# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import json
import hashlib
import pytest
from fastapi import HTTPException
from profed.components.api.http import (ActivityPubJSONResponse,
                                        MastodonJSONResponse,
                                        PrivateActivityPubResponse,
                                        PublicActivityPubResponse,
                                        not_found_if_none)
from profed.sanitize import skip_source


def test_activitypub_response_sanitises_body():
    response = ActivityPubJSONResponse({"type": "Create", "object": {"content": "<p>hi</p><script>evil</script>"}})

    assert json.loads(response.body)["object"]["content"] == "<p>hi</p>"


def test_mastodon_response_sanitises_note():
    response = MastodonJSONResponse({"note": "<p>bio</p><script>evil</script>"})

    assert json.loads(response.body)["note"] == "<p>bio</p>"


def test_mastodon_response_skip_leaves_source_raw():
    response = MastodonJSONResponse({"note": "<p>x</p><script>s</script>",
                                     "source": {"note": "raw <b>markup</b>"}},
                                    skip=skip_source)

    body = json.loads(response.body)
    assert body["note"] == "<p>x</p>"
    assert body["source"]["note"] == "raw <b>markup</b>"


def test_a_plain_activitypub_response_may_be_cached_by_anyone():
    assert ActivityPubJSONResponse({"type": "Note"}).headers["cache-control"] == "max-age=180, public"


def test_a_plain_activitypub_response_carries_no_etag():
    assert "etag" not in ActivityPubJSONResponse({"type": "Note"}).headers


def test_a_public_response_carries_the_hash_of_what_it_sends():
    response = PublicActivityPubResponse({"type": "Note"})

    assert response.headers["etag"] == f'"{hashlib.sha256(response.body).hexdigest()}"'


def test_a_public_response_varies_with_the_signature():
    assert PublicActivityPubResponse({"type": "Note"}).headers["vary"] == "Signature"


def test_a_public_response_may_still_be_cached_by_anyone():
    assert PublicActivityPubResponse({"type": "Note"}).headers["cache-control"] == "max-age=180, public"


def test_a_private_response_may_only_be_cached_by_its_reader():
    assert PrivateActivityPubResponse({"type": "Note"}).headers["cache-control"] == "max-age=180, private"


def test_a_private_response_keeps_the_etag_and_the_vary():
    response = PrivateActivityPubResponse({"type": "Note"})

    assert response.headers["vary"] == "Signature"
    assert response.headers["etag"] == f'"{hashlib.sha256(response.body).hexdigest()}"'


def test_a_caller_may_override_a_default_header():
    response = PublicActivityPubResponse({"type": "Note"}, headers={"Cache-Control": "no-store"})

    assert response.headers["cache-control"] == "no-store"


def test_a_caller_may_add_a_header_of_its_own():
    assert PublicActivityPubResponse({"type": "Note"}, headers={"X-Thing": "yes"}).headers["x-thing"] == "yes"


@pytest.mark.parametrize("kind", [ActivityPubJSONResponse,
                                  PublicActivityPubResponse,
                                  PrivateActivityPubResponse,
                                  MastodonJSONResponse])
def test_a_response_may_carry_another_status(kind):
    assert (kind({"type": "Note"}).status_code, kind({"type": "Note"}, status_code=202).status_code) == (200, 202)


def test_a_found_value_passes_the_not_found_check_unchanged():
    assert not_found_if_none({}, "account_not_found") == {}


def test_a_missing_value_answers_404_with_the_given_detail():
    with pytest.raises(HTTPException) as caught:
        not_found_if_none(None, "account_not_found")

    assert (caught.value.status_code, caught.value.detail) == (404, "account_not_found")


def test_a_missing_value_without_detail_answers_a_plain_404():
    with pytest.raises(HTTPException) as caught:
        not_found_if_none(None)

    assert (caught.value.status_code, caught.value.detail) == (404, "Not Found")

