# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import pytest

from profed.models.organization import credits_members


@pytest.mark.parametrize("profile", [{}, {"credit_members": True}, {"credit_members": None}])
def test_an_organization_credits_its_members_unless_switched_off(profile):
    assert credits_members(profile)


def test_switched_off_it_names_the_organization_alone():
    assert not credits_members({"credit_members": False})

