# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from pydantic import BaseModel, ConfigDict, Field


class ScaledImage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    media_id: str = Field(min_length=1)
    variants: set[str] = Field(min_length=1)


def with_variants() -> str:
    return """(SELECT
                   jsonb_object_agg(entry.key,
                                    CASE
                                        WHEN entry.key IN ('avatar', 'header') AND entry.value->>'media_id' = $2
                                        THEN jsonb_set(entry.value, '{variants}', $3::jsonb)
                                        ELSE entry.value
                                    END)
               FROM
                   jsonb_each(profile) AS entry)"""


def still_shown() -> str:
    return "$2 IN (profile->'avatar'->>'media_id', profile->'header'->>'media_id')"

