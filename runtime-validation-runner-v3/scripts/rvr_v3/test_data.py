from __future__ import annotations

import re
from copy import deepcopy
from typing import Any


_REFERENCE_PATTERN = re.compile(r"\$\{testData\.([A-Za-z_][A-Za-z0-9_]*)\}")
_NAME_TOKEN_LENGTH = 8
_DEFAULT_MAX_LENGTH = 64
_MIN_MAX_LENGTH = 8
_SAFE_NAME_PART = re.compile(r"[^A-Za-z0-9]+")
_DEFAULT_NAME_POLICY = "alnum-dash"
_NAME_POLICY_ALNUM = "alnum"
_NAME_POLICIES = {_DEFAULT_NAME_POLICY, _NAME_POLICY_ALNUM}


class GeneratedDataError(ValueError):
    """Raised when generated non-sensitive test data is malformed or unresolved."""


def create_generated_test_data(scenario: dict[str, Any], *, execution_id: str) -> dict[str, str]:
    """Create one stable, scenario-owned generated value set for an execution."""
    test_data = _mapping(scenario.get("testData"))
    ownership = _mapping(test_data.get("ownership"))
    prefix = ownership.get("prefix")
    name_policy = ownership.get("namePolicy", _DEFAULT_NAME_POLICY)
    generated = _mapping(test_data.get("generated"))
    if not generated:
        return {}
    if not isinstance(prefix, str) or not prefix:
        raise GeneratedDataError("Generated test data requires testData.ownership.prefix")
    if not isinstance(name_policy, str) or name_policy not in _NAME_POLICIES:
        raise GeneratedDataError("Generated test data requires a supported testData.ownership.namePolicy")

    token = _safe_name_part(execution_id, separator="")[:_NAME_TOKEN_LENGTH]
    if len(token) != _NAME_TOKEN_LENGTH:
        raise GeneratedDataError("Generated test data requires an execution id with at least eight safe characters")

    values: dict[str, str] = {}
    for key, raw_spec in generated.items():
        if not isinstance(key, str) or not key:
            raise GeneratedDataError("Generated test data keys must be non-empty strings")
        spec = _mapping(raw_spec)
        stem = spec.get("stem", key)
        max_length = spec.get("maxLength", _DEFAULT_MAX_LENGTH)
        if not isinstance(stem, str) or not stem:
            raise GeneratedDataError(f"Generated test data {key} requires a non-empty stem")
        if not isinstance(max_length, int) or max_length < _MIN_MAX_LENGTH:
            raise GeneratedDataError(f"Generated test data {key} maxLength must be an integer of at least {_MIN_MAX_LENGTH}")
        values[key] = _generated_name(prefix, stem, token, max_length, name_policy)
    return values


def expand_test_data_templates(value: Any, generated_values: dict[str, str]) -> Any:
    """Expand generated test-data references recursively without mutating input documents."""
    if isinstance(value, str):
        return _REFERENCE_PATTERN.sub(lambda match: _reference_value(match.group(1), generated_values), value)
    if isinstance(value, list):
        return [expand_test_data_templates(item, generated_values) for item in value]
    if isinstance(value, dict):
        return {str(key): expand_test_data_templates(item, generated_values) for key, item in value.items()}
    return deepcopy(value)


def _generated_name(prefix: str, stem: str, token: str, max_length: int, name_policy: str) -> str:
    separator = "" if name_policy == _NAME_POLICY_ALNUM else "-"
    safe_prefix = _safe_name_part(prefix, separator=separator, preserve_trailing_separator=True)
    safe_stem = _safe_name_part(stem, separator=separator)
    separator_budget = len(safe_prefix) + len(separator) + len(token)
    available_stem_length = max_length - separator_budget
    if available_stem_length < 1:
        raise GeneratedDataError("Generated test data maxLength is too small for ownership prefix and execution token")
    return f"{safe_prefix}{safe_stem[:available_stem_length]}{separator}{token}"


def _reference_value(key: str, generated_values: dict[str, str]) -> str:
    value = generated_values.get(key)
    if value is None:
        raise GeneratedDataError(f"Unknown test data reference: {key}")
    return value


def _safe_name_part(
    value: str,
    *,
    separator: str,
    preserve_trailing_separator: bool = False,
) -> str:
    normalized = _SAFE_NAME_PART.sub(separator, value)
    if separator:
        normalized = normalized.strip(separator)
    if not normalized:
        raise GeneratedDataError("Generated test data names must contain letters or digits")
    return f"{normalized}{separator}" if preserve_trailing_separator else normalized


def _mapping(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}
