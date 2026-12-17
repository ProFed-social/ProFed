# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from typing import ClassVar

from profed.identity import actor_url_from_username, profile_url_from_username
from profed.core.media_storage import media_storage
from profed.models.resume import Resume
from profed.models.user_profile import UserProfile

from .actor import Actor


def _property_values(fields) -> list[dict]:
    return [{"type": "PropertyValue", "name": field["name"], "value": field["value"]}
            for field in fields
            if isinstance(field, dict) and field.get("name") and field.get("value")]


def _image_object(ref, variant):
    return ({"type": "Image",
             "url": media_storage().url_for(ref.media_id,
                                            (variant
                                             if variant in ref.variants else
                                             None))}
            if ref is not None else
            None)


class Person(Actor):
    _base_context: ClassVar[list[str | dict[str, str]]] = \
            ["https://www.w3.org/ns/activitystreams",
             {"profed": "https://profed.social/ns#",
              "resume": "profed:resume"},
             {"manuallyApprovesFollowers": "as:manuallyApprovesFollowers"},
             {"toot": "http://joinmastodon.org/ns#", "discoverable": "toot:discoverable"}]

    type: str = "Person"
    url: str | None = None
    name: str | None = None
    summary: str | None = None
    icon:  dict | None = None
    image: dict | None = None
    inbox: str
    outbox: str
    followers: str | None = None
    resume: Resume | None = None
    attachment: list[dict] | None = None
    publicKey: dict | None = None
    published: str | None = None
    manuallyApprovesFollowers: bool | None = None
    discoverable: bool | None = None

    @classmethod
    def from_user(cls, profile: UserProfile, published: str | None = None) -> "Person":
        actor_url = actor_url_from_username(profile.username)
        return cls(id=actor_url,
                   type="Service" if profile.bot else "Person",
                   url=profile_url_from_username(profile.username),
                   preferredUsername=profile.username,
                   name=profile.name,
                   summary=profile.summary,
                   resume=profile.resume,
                   attachment=_property_values(profile.fields) or None,
                   inbox=f"{actor_url}/inbox",
                   outbox=f"{actor_url}/outbox",
                   followers=f"{actor_url}/followers",
                   publicKey=(None
                              if getattr(profile, "public_key_pem", None) is None else
                              {"id": f"{actor_url}#main-key",
                               "type": "Key",
                               "owner": actor_url,
                               "publicKeyPem": profile.public_key_pem}),
                   icon=_image_object(profile.avatar, "large"),
                   image=_image_object(profile.header, "wide"),
                   published=published,
                   manuallyApprovesFollowers=profile.locked or None,
                   discoverable=profile.discoverable)

