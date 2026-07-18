from __future__ import annotations

import re

import pytest

from rvr_v3.test_data import GeneratedDataError, create_generated_test_data, expand_test_data_templates


def test_generated_values_are_unique_per_execution_and_stable_within_context() -> None:
    scenario = {
        "testData": {
            "ownership": {"prefix": "RVR-FAVORITE-CI-"},
            "generated": {
                "favoriteGroup": {"stem": "group", "maxLength": 32},
                "renamedFavoriteGroup": {"stem": "group-renamed", "maxLength": 32},
            },
        }
    }

    first = create_generated_test_data(scenario, execution_id="0123456789abcdef")
    second = create_generated_test_data(scenario, execution_id="fedcba9876543210")

    assert first["favoriteGroup"] == "RVR-FAVORITE-CI-group-01234567"
    assert first["renamedFavoriteGroup"] == "RVR-FAVORITE-CI-group-r-01234567"
    assert first["favoriteGroup"] != second["favoriteGroup"]
    assert re.fullmatch(r"RVR-FAVORITE-CI-[A-Za-z0-9-]+", first["favoriteGroup"])


def test_generated_values_support_an_alphanumeric_name_policy() -> None:
    scenario = {
        "testData": {
            "ownership": {"prefix": "RVR-FAVORITE-CI-", "namePolicy": "alnum"},
            "generated": {
                "favoriteGroup": {"stem": "group", "maxLength": 32},
            },
        }
    }

    values = create_generated_test_data(scenario, execution_id="0123456789abcdef")

    assert values["favoriteGroup"] == "RVRFAVORITECIgroup01234567"
    assert re.fullmatch(r"[A-Za-z0-9]+", values["favoriteGroup"])


def test_template_expansion_reuses_generated_values_in_locators_and_assertions() -> None:
    values = {"favoriteGroup": "RVR-FAVORITE-CI-group-01234567"}
    document = {
        "bridge": {"testId": "favorite.tree.group.${testData.favoriteGroup}"},
        "assertion": {"equals": "${testData.favoriteGroup}"},
    }

    assert expand_test_data_templates(document, values) == {
        "bridge": {"testId": "favorite.tree.group.RVR-FAVORITE-CI-group-01234567"},
        "assertion": {"equals": "RVR-FAVORITE-CI-group-01234567"},
    }


def test_template_expansion_rejects_unknown_generated_value() -> None:
    with pytest.raises(GeneratedDataError, match="Unknown test data reference: missing"):
        expand_test_data_templates("${testData.missing}", {"known": "value"})
