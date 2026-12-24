# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from profed.components.profile_importer.normalizer import normalize_mf2_to_profile


def resume_with(entries: list) -> dict:
    return {"items": [{"type": ["h-resume"],
                       "properties": {"name": ["Alice"],
                                      "experience": entries,
                                      "education": entries,
                                      "x-project": entries,
                                      "skill": ["", "Python"]}}]}


def test_empty_entries_do_not_reach_the_profile():
    profile, _ = normalize_mf2_to_profile(resume_with([{"type": ["h-entry"], "properties": {}}, ""]), "alice")

    assert profile.resume.model_dump(exclude_none=True) == {"experience": [],
                                                            "education": [],
                                                            "projects": [],
                                                            "skills": [{"name": "Python"}],
                                                            "references": []}

