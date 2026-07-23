from __future__ import annotations

import hashlib
import json
import math
import re
from dataclasses import dataclass
from typing import Any

from rvr_v3.fixture_bridge import SAFE_PROPERTIES
from rvr_v3.models import LocatorSet, RuntimeConfig, Scenario


API_VERSION = "runtime-validation-runner-v3/v1"
MUTATING_ACTIONS = {
    "click",
    "delete_if_exists",
    "doubleClick",
    "drag",
    "rightClick",
    "select",
    "toggle",
    "type",
}
DESTRUCTIVE_ACTIONS = {"delete_if_exists"}
INPUT_LIKE_ROLES = {"combobox", "input", "password", "searchbox", "textbox"}
_ENV_NAME_PATTERN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_GENERATED_TEST_DATA_REFERENCE_PATTERN = re.compile(r"\$\{testData\.([A-Za-z_][A-Za-z0-9_]*)\}")


class ValidationError(ValueError):
    """Stable validation failure for user-facing policy errors."""


@dataclass(frozen=True)
class ValidationResult:
    ok: bool
    errors: tuple[str, ...] = ()


def validate_documents(
    scenario: Scenario,
    locators: LocatorSet,
    runtime_config: RuntimeConfig,
) -> ValidationResult:
    errors: list[str] = []
    errors.extend(_validate_document_headers(scenario, locators, runtime_config))

    locator_map = _validate_locator_map(locators.raw, errors)
    runtime_secrets = _mapping(runtime_config.raw.get("secrets"))
    scenario_review = _review_metadata(scenario.metadata)
    scenario_review_state = _validate_review("scenario", scenario_review, errors, require_document_hashes=True)
    if scenario_review_state == "reviewed":
        _validate_review_stamp_binding(scenario.raw, locators.raw, scenario_review, errors)
    for target, locator in locator_map.items():
        bridge = _mapping(locator.get("bridge"))
        _validate_input_like_sensitivity(target, bridge, errors)
        _validate_review(f"locator {target}", _review_metadata(bridge), errors)

    if _evidence_mode(runtime_config.raw) != "redacted-summary":
        errors.append("Runtime config evidence.mode must be redacted-summary")
    _validate_runtime_env_file(runtime_config.raw, errors)
    _validate_runtime_bridge(runtime_config.raw, errors)
    _validate_runtime_log_sources(runtime_config.raw, errors)

    steps = _validate_step_block(scenario.raw, "steps", errors)
    cleanup_steps = _validate_step_block(scenario.raw, "cleanup", errors)
    test_data = _mapping(scenario.raw.get("testData"))
    ownership = _mapping(test_data.get("ownership"))
    ownership_prefix = ownership.get("prefix")
    _validate_generated_test_data(test_data, ownership_prefix, errors)
    generated_test_data_keys = _generated_test_data_keys(test_data)

    for index, step in enumerate(steps):
        action = str(step.get("action", ""))
        target = step.get("target")
        if action in DESTRUCTIVE_ACTIONS:
            errors.append("delete_if_exists is allowed only in cleanup")
        if _action_needs_target(action) and isinstance(target, str) and target not in locator_map:
            errors.append(f"Step {index} target {target} is not defined in locators")
        _validate_step_postcondition(index, step, locator_map, errors)
        _validate_ensure_step(index, step, locator_map, errors)
        _validate_drag_step(index, step, errors)
        _validate_sensitive_step(index, step, locator_map, runtime_secrets, errors)
        if (
            scenario_review_state == "reviewed"
            and action in MUTATING_ACTIONS
            and isinstance(target, str)
        ):
            locator_review = _review_metadata(
                _mapping(_mapping(locator_map.get(target)).get("bridge"))
            )
            if locator_review.get("state") != "reviewed":
                errors.append(f"Reviewed mutating step {index} target {target} requires reviewed locator")

    for step in cleanup_steps:
        if step.get("action") == "delete_if_exists":
            if not isinstance(ownership_prefix, str) or not ownership_prefix:
                errors.append("cleanup delete_if_exists requires testData.ownership.prefix")
            if not _match_uses_owned_value(
                _mapping(step.get("match")),
                ownership_prefix,
                generated_test_data_keys,
            ):
                errors.append("cleanup delete_if_exists requires scenario-owned match value")
            _validate_cleanup_assertions(step, locator_map, errors)
            if not (_cleanup_has_postcondition(step, locator_map) or _delete_reports_not_found_success(step)):
                errors.append("cleanup delete_if_exists requires post-cleanup assertion or not-found success")

    _validate_generated_test_data_references(
        (scenario.raw, locators.raw),
        generated_test_data_keys,
        errors,
    )
    _validate_final_state_assertions(scenario.raw, locator_map, errors)

    if _is_write_scenario(scenario.raw):
        if not isinstance(ownership_prefix, str) or not ownership_prefix:
            errors.append("Write scenario requires testData.ownership.prefix")
        if not _has_meaningful_cleanup(
            cleanup_steps,
            ownership_prefix,
            generated_test_data_keys,
            locator_map,
        ) and not _has_final_state_assertion(scenario.raw, locator_map):
            errors.append("Write scenario requires cleanup or final-state assertion")

    if errors:
        raise ValidationError(errors[0])
    return ValidationResult(ok=True)


def _validate_document_headers(
    scenario: Scenario,
    locators: LocatorSet,
    runtime_config: RuntimeConfig,
) -> list[str]:
    expected = (
        (scenario, "Scenario", "scenario"),
        (locators, "LocatorSet", "locators"),
        (runtime_config, "RuntimeConfig", "runtime config"),
    )
    errors: list[str] = []
    for document, kind, label in expected:
        if document.api_version != API_VERSION:
            errors.append(f"Invalid {label} apiVersion: {document.api_version}")
        if document.kind != kind:
            errors.append(f"Invalid {label} kind: {document.kind}")
    return errors


def _validate_review(
    label: str,
    review: dict[str, Any],
    errors: list[str],
    *,
    require_document_hashes: bool = False,
) -> str:
    state = review.get("state", "generated")
    if state not in {"generated", "reviewed"}:
        errors.append(f"Invalid {label} review.state: {state}")
        return str(state)
    if state == "reviewed":
        if not review.get("reviewer"):
            errors.append(f"Reviewed {label} requires reviewer")
        if not _has_review_stamp(review, require_document_hashes=require_document_hashes):
            errors.append(f"Reviewed {label} requires reviewedAt or review stamp")
    return str(state)


def _validate_sensitive_step(
    index: int,
    step: dict[str, Any],
    locator_map: dict[str, dict[str, Any]],
    runtime_secrets: dict[str, Any],
    errors: list[str],
) -> None:
    target = step.get("target")
    if not isinstance(target, str):
        return
    bridge = _mapping(_mapping(locator_map.get(target)).get("bridge"))
    if bridge.get("sensitive") is not True:
        return
    value = step.get("value")
    if (
        not isinstance(value, dict)
        or not isinstance(value.get("secretRef"), str)
        or not value["secretRef"]
    ):
        errors.append(f"Sensitive locator {target} requires value.secretRef")
        return
    if set(value) != {"secretRef"}:
        errors.append(f"Sensitive locator {target} value must contain only secretRef")
        return
    secret_ref = value["secretRef"]
    if secret_ref not in runtime_secrets:
        errors.append(f"SecretRef {secret_ref} is not defined in runtime config secrets")


def _validate_input_like_sensitivity(
    target: str,
    bridge: dict[str, Any],
    errors: list[str],
) -> None:
    if bridge.get("role") not in INPUT_LIKE_ROLES:
        return
    if not isinstance(bridge.get("sensitive"), bool):
        errors.append(f"Input locator {target} requires bridge.sensitive boolean")


def _validate_locator_map(raw: dict[str, Any], errors: list[str]) -> dict[str, dict[str, Any]]:
    locators = raw.get("locators")
    if not isinstance(locators, dict):
        errors.append("Expected locators mapping")
        return {}

    locator_map: dict[str, dict[str, Any]] = {}
    for key, value in locators.items():
        target = str(key)
        if not isinstance(value, dict):
            errors.append(f"Expected locator {target} mapping")
            continue
        locator_map[target] = value
    return locator_map


def _validate_step_block(raw: dict[str, Any], block: str, errors: list[str]) -> list[dict[str, Any]]:
    if block not in raw:
        return []
    value = raw.get(block)
    if not isinstance(value, list):
        errors.append(f"Expected {block} list")
        return []

    steps: list[dict[str, Any]] = []
    for index, item in enumerate(value):
        if not isinstance(item, dict):
            errors.append(f"Expected {block}[{index}] mapping")
            continue
        steps.append(item)
    return steps


def _mapping(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _sequence(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _review_metadata(container: dict[str, Any]) -> dict[str, Any]:
    return _mapping(container.get("review"))


def _has_review_stamp(review: dict[str, Any], *, require_document_hashes: bool = False) -> bool:
    stamp = review.get("reviewStamp")
    if not isinstance(stamp, dict):
        return False
    has_timestamp = bool(stamp.get("reviewedAt") or stamp.get("timestamp"))
    if require_document_hashes:
        return (
            has_timestamp
            and isinstance(stamp.get("scenarioHash"), str)
            and bool(stamp["scenarioHash"])
            and isinstance(stamp.get("locatorHash"), str)
            and bool(stamp["locatorHash"])
        )
    has_proof_binding = any(
        stamp.get(key)
        for key in ("hash", "traceHash", "scenarioHash", "locatorHash")
    )
    return has_timestamp and has_proof_binding


def _validate_review_stamp_binding(
    scenario_raw: dict[str, Any],
    locators_raw: dict[str, Any],
    review: dict[str, Any],
    errors: list[str],
) -> None:
    stamp = _mapping(review.get("reviewStamp"))
    scenario_hash = stamp.get("scenarioHash")
    locator_hash = stamp.get("locatorHash")
    if not isinstance(scenario_hash, str) or not isinstance(locator_hash, str):
        return
    if (
        scenario_hash != _canonical_digest(_scenario_hash_payload(scenario_raw))
        or locator_hash != _canonical_digest(locators_raw)
    ):
        errors.append("Reviewed scenario review stamp does not match current documents")


def _scenario_hash_payload(raw: dict[str, Any]) -> dict[str, Any]:
    return _drop_nested_key(raw, ("metadata", "review", "reviewStamp"))


def _drop_nested_key(value: Any, path: tuple[str, ...]) -> Any:
    if isinstance(value, list):
        return [_drop_nested_key(item, path) for item in value]
    if not isinstance(value, dict):
        return value

    copied: dict[str, Any] = {}
    for key, item in value.items():
        if path and key == path[0]:
            if len(path) == 1:
                continue
            copied[key] = _drop_nested_key(item, path[1:])
        else:
            copied[key] = _drop_nested_key(item, path)
    return copied


def _canonical_digest(value: Any) -> str:
    canonical = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return f"sha256:{hashlib.sha256(canonical.encode('utf-8')).hexdigest()}"


def _evidence_mode(raw: dict[str, Any]) -> str:
    evidence = _mapping(raw.get("evidence"))
    return str(evidence.get("mode", ""))


def _validate_generated_test_data(test_data: dict[str, Any], ownership_prefix: Any, errors: list[str]) -> None:
    ownership = _mapping(test_data.get("ownership"))
    name_policy = ownership.get("namePolicy", "alnum-dash")
    if not isinstance(name_policy, str) or name_policy not in {"alnum", "alnum-dash"}:
        errors.append("testData.ownership.namePolicy must be alnum or alnum-dash")
    generated = test_data.get("generated")
    if generated is None:
        return
    if not isinstance(generated, dict):
        errors.append("testData.generated must be a mapping")
        return
    if not isinstance(ownership_prefix, str) or not ownership_prefix:
        errors.append("testData.generated requires testData.ownership.prefix")
    for key, raw_spec in generated.items():
        if not isinstance(key, str) or not key:
            errors.append("testData.generated keys must be non-empty strings")
            continue
        if not isinstance(raw_spec, dict):
            errors.append(f"testData.generated.{key} must be a mapping")
            continue
        stem = raw_spec.get("stem", key)
        max_length = raw_spec.get("maxLength", 64)
        if not isinstance(stem, str) or not stem:
            errors.append(f"testData.generated.{key}.stem must be a non-empty string")
        if not isinstance(max_length, int) or max_length < 8:
            errors.append(f"testData.generated.{key}.maxLength must be an integer of at least 8")


def _generated_test_data_keys(test_data: dict[str, Any]) -> set[str]:
    """Return declared generated keys that are safe to use for reference checks."""

    generated = test_data.get("generated")
    if not isinstance(generated, dict):
        return set()
    return {key for key in generated if isinstance(key, str) and key}


def _validate_generated_test_data_references(
    documents: tuple[dict[str, Any], ...],
    generated_keys: set[str],
    errors: list[str],
) -> None:
    """Reject unresolved generated references before review, proof, or execution."""

    unknown_keys: set[str] = set()
    malformed_generated_ref = False

    def visit(value: Any) -> None:
        nonlocal malformed_generated_ref
        if isinstance(value, str):
            unknown_keys.update(
                key
                for key in _GENERATED_TEST_DATA_REFERENCE_PATTERN.findall(value)
                if key not in generated_keys
            )
            return
        if isinstance(value, list):
            for item in value:
                visit(item)
            return
        if not isinstance(value, dict):
            return
        if "generatedRef" in value:
            generated_ref = value.get("generatedRef")
            if not isinstance(generated_ref, str) or not generated_ref:
                malformed_generated_ref = True
            elif generated_ref not in generated_keys:
                unknown_keys.add(generated_ref)
        for item in value.values():
            visit(item)

    for document in documents:
        visit(document)
    if malformed_generated_ref:
        errors.append("value.generatedRef must be a non-empty string")
    for key in sorted(unknown_keys):
        errors.append(f"Unknown generated test data reference: {key}")


def _validate_runtime_env_file(raw: dict[str, Any], errors: list[str]) -> None:
    env_file = raw.get("envFile")
    if env_file is not None and not isinstance(env_file, str):
        errors.append("Runtime config envFile must be a string")


def _validate_runtime_bridge(raw: dict[str, Any], errors: list[str]) -> None:
    bridge = raw.get("bridge")
    if bridge is None:
        return
    if not isinstance(bridge, dict):
        errors.append("Runtime config bridge must be a mapping")
        return
    for key in ("url", "tokenEnv", "bridgeSessionId", "windowBinding"):
        value = bridge.get(key)
        if value is not None and not isinstance(value, str):
            errors.append(f"Runtime config bridge.{key} must be a string")
    _validate_env_name(bridge.get("tokenEnv"), "Runtime config bridge.tokenEnv", errors)


def _validate_runtime_log_sources(raw: dict[str, Any], errors: list[str]) -> None:
    evidence = _mapping(raw.get("evidence"))
    logs = evidence.get("logs")
    if logs is None:
        return
    if not isinstance(logs, dict):
        errors.append("Runtime config evidence.logs must be a mapping")
        return
    root_kinds = [
        key
        for key in ("root", "rootEnv")
        if key in logs and logs.get(key) not in (None, False, "")
    ]
    if len(root_kinds) > 1:
        errors.append("Runtime config evidence.logs must define at most one of root or rootEnv")
    if "root" in logs and not isinstance(logs.get("root"), str):
        errors.append("Runtime config evidence.logs.root must be a string")
    if "rootEnv" in logs and not isinstance(logs.get("rootEnv"), str):
        errors.append("Runtime config evidence.logs.rootEnv must be a string")
    _validate_env_name(logs.get("rootEnv"), "Runtime config evidence.logs.rootEnv", errors)
    tail_lines = logs.get("tailLines")
    if tail_lines is not None:
        try:
            parsed_tail_lines = int(tail_lines)
        except (TypeError, ValueError):
            errors.append("Runtime config evidence.logs.tailLines must be an integer")
        else:
            if parsed_tail_lines < 1:
                errors.append("Runtime config evidence.logs.tailLines must be at least 1")
    sources = logs.get("sources", [])
    if not isinstance(sources, list):
        errors.append("Runtime config evidence.logs.sources must be a list")
        return
    for index, source in enumerate(sources):
        if not isinstance(source, dict):
            errors.append(f"Runtime config evidence.logs.sources[{index}] must be a mapping")
            continue
        source_kinds = [
            key
            for key in ("path", "pathEnv", "glob", "globEnv", "bridge")
            if key in source and source.get(key) not in (None, False, "")
        ]
        if len(source_kinds) != 1:
            errors.append(
                f"Runtime config evidence.logs.sources[{index}] must define exactly one of path, pathEnv, glob, globEnv, or bridge"
            )
        if "path" in source and not isinstance(source.get("path"), str):
            errors.append(f"Runtime config evidence.logs.sources[{index}].path must be a string")
        if "pathEnv" in source and not isinstance(source.get("pathEnv"), str):
            errors.append(f"Runtime config evidence.logs.sources[{index}].pathEnv must be a string")
        _validate_env_name(
            source.get("pathEnv"),
            f"Runtime config evidence.logs.sources[{index}].pathEnv",
            errors,
        )
        if "glob" in source and not isinstance(source.get("glob"), str):
            errors.append(f"Runtime config evidence.logs.sources[{index}].glob must be a string")
        if "globEnv" in source and not isinstance(source.get("globEnv"), str):
            errors.append(f"Runtime config evidence.logs.sources[{index}].globEnv must be a string")
        _validate_env_name(
            source.get("globEnv"),
            f"Runtime config evidence.logs.sources[{index}].globEnv",
            errors,
        )
        if "bridge" in source and source.get("bridge") is not True:
            errors.append(f"Runtime config evidence.logs.sources[{index}].bridge must be true")
        if "name" in source and not isinstance(source.get("name"), str):
            errors.append(f"Runtime config evidence.logs.sources[{index}].name must be a string")


def _validate_env_name(value: Any, label: str, errors: list[str]) -> None:
    if isinstance(value, str) and value and not _ENV_NAME_PATTERN.fullmatch(value):
        errors.append(f"{label} must be a valid environment variable name")


def _is_write_scenario(raw: dict[str, Any]) -> bool:
    for block_name in ("steps", "cleanup"):
        for step in _sequence(raw.get(block_name)):
            if isinstance(step, dict) and (step.get("writes") is True or step.get("write") is True):
                return True
    return bool(_mapping(raw.get("testData")))


def _has_final_state_assertion(raw: dict[str, Any], locator_map: dict[str, dict[str, Any]]) -> bool:
    for assertion in _sequence(raw.get("finalStateAssertions")):
        if _is_executable_condition(assertion, locator_map):
            return True
    for assertion in _sequence(raw.get("assertions")):
        if (
            isinstance(assertion, dict)
            and assertion.get("finalState") is True
            and _is_executable_condition(assertion, locator_map)
        ):
            return True
    return False


def _has_meaningful_cleanup(
    cleanup_steps: list[dict[str, Any]],
    ownership_prefix: Any,
    generated_test_data_keys: set[str],
    locator_map: dict[str, dict[str, Any]],
) -> bool:
    for step in cleanup_steps:
        if step.get("action") != "delete_if_exists":
            continue
        if not isinstance(ownership_prefix, str) or not ownership_prefix:
            continue
        if not _match_uses_owned_value(
            _mapping(step.get("match")),
            ownership_prefix,
            generated_test_data_keys,
        ):
            continue
        if _cleanup_has_postcondition(step, locator_map):
            return True
    return False


def _match_uses_owned_value(
    match: dict[str, Any],
    ownership_prefix: Any,
    generated_test_data_keys: set[str],
) -> bool:
    values = list(match.values())
    if not values:
        return False
    for value in values:
        if not isinstance(value, str):
            continue
        if value == "${testData.ownership.prefix}":
            return True
        generated_match = _GENERATED_TEST_DATA_REFERENCE_PATTERN.fullmatch(value)
        if generated_match is not None and generated_match.group(1) in generated_test_data_keys:
            return True
        if (
            isinstance(ownership_prefix, str)
            and value.startswith(ownership_prefix)
            and len(value) > len(ownership_prefix)
            and "${" not in value
        ):
            return True
    return False


def _cleanup_has_postcondition(step: dict[str, Any], locator_map: dict[str, dict[str, Any]]) -> bool:
    return any(
        _is_executable_condition(step.get(key), locator_map)
        for key in ("postcondition", "postCleanupAssertion", "assertion")
    )


def _validate_cleanup_assertions(
    step: dict[str, Any],
    locator_map: dict[str, dict[str, Any]],
    errors: list[str],
) -> None:
    for key in ("postcondition", "postCleanupAssertion", "assertion"):
        assertion = step.get(key)
        if isinstance(assertion, dict):
            _validate_condition_mapping(assertion, "cleanup assertion", locator_map, errors)


def _validate_final_state_assertions(
    raw: dict[str, Any],
    locator_map: dict[str, dict[str, Any]],
    errors: list[str],
) -> None:
    for assertion in _sequence(raw.get("finalStateAssertions")):
        if isinstance(assertion, dict):
            _validate_condition_mapping(assertion, "final-state assertion", locator_map, errors)
    for assertion in _sequence(raw.get("assertions")):
        if isinstance(assertion, dict) and assertion.get("finalState") is True:
            _validate_condition_mapping(assertion, "final-state assertion", locator_map, errors)


def _validate_step_postcondition(
    index: int,
    step: dict[str, Any],
    locator_map: dict[str, dict[str, Any]],
    errors: list[str],
) -> None:
    is_wait_step = step.get("action") == "wait"
    if is_wait_step and ("property" in step or "equals" in step):
        _validate_condition_mapping(step, "wait condition", locator_map, errors)
    postcondition = step.get("postcondition")
    if isinstance(postcondition, dict):
        _validate_condition_mapping(postcondition, "postcondition", locator_map, errors)
    elif postcondition is not None:
        errors.append(f"Step {index} postcondition must be a mapping")
    elif is_wait_step and "property" not in step and "equals" not in step:
        errors.append(f"Step {index} wait requires property/equals or postcondition")


def _validate_ensure_step(
    index: int,
    step: dict[str, Any],
    locator_map: dict[str, dict[str, Any]],
    errors: list[str],
) -> None:
    if step.get("action") != "ensure":
        return
    _validate_condition_mapping(step, "ensure condition", locator_map, errors)
    when_false = step.get("whenFalse")
    if not isinstance(when_false, dict):
        errors.append(f"Step {index} ensure requires whenFalse mapping")
        return
    if set(when_false) != {"action", "target"} or when_false.get("action") != "click":
        errors.append(f"Step {index} ensure whenFalse must contain only click action and target")
        return
    target = when_false.get("target")
    if not isinstance(target, str) or target not in locator_map:
        errors.append(f"Step {index} ensure whenFalse target {target} is not defined in locators")


def _validate_drag_step(index: int, step: dict[str, Any], errors: list[str]) -> None:
    """Reject malformed or no-op drag vectors before deterministic execution."""

    if step.get("action") != "drag":
        return
    if "deltaX" not in step or "deltaY" not in step:
        errors.append(f"Step {index} drag requires deltaX and deltaY")
        return
    deltas: list[int | float] = []
    for key in ("deltaX", "deltaY"):
        value = step[key]
        if isinstance(value, bool) or not isinstance(value, int | float) or not math.isfinite(value):
            errors.append(f"Step {index} drag {key} must be a finite number")
            return
        deltas.append(value)
    if deltas == [0, 0]:
        errors.append(f"Step {index} drag requires a non-zero delta")


def _validate_condition_mapping(
    condition: dict[str, Any],
    label: str,
    locator_map: dict[str, dict[str, Any]],
    errors: list[str],
) -> None:
    target = condition.get("target")
    property_name = condition.get("property")
    if not isinstance(target, str) or not isinstance(property_name, str) or "equals" not in condition:
        errors.append(f"Malformed {label}")
        return
    if target not in locator_map:
        errors.append(f"{label.title()} target {target} is not defined in locators")
    if property_name not in SAFE_PROPERTIES:
        errors.append(f"Property {property_name} is not supported in {label}")
    timeout_ms = condition.get("timeoutMs")
    if timeout_ms is not None and (
        isinstance(timeout_ms, bool) or not isinstance(timeout_ms, int) or not 1 <= timeout_ms <= 30_000
    ):
        errors.append(f"{label.title()} timeoutMs must be an integer from 1 to 30000")


def _is_executable_condition(value: Any, locator_map: dict[str, dict[str, Any]]) -> bool:
    if not isinstance(value, dict):
        return False
    target = value.get("target")
    property_name = value.get("property")
    return (
        isinstance(target, str)
        and target in locator_map
        and isinstance(property_name, str)
        and property_name in SAFE_PROPERTIES
        and "equals" in value
    )


def _delete_reports_not_found_success(step: dict[str, Any]) -> bool:
    return any(step.get(key) is True for key in ("notFoundOk", "notFoundIsSuccess", "reportsNotFoundAsSuccess"))


def _action_needs_target(action: str) -> bool:
    return action in {
        "assert_not_exists",
        "click",
        "delete_if_exists",
        "doubleClick",
        "drag",
        "focus",
        "rightClick",
        "select",
        "toggle",
        "type",
        "ensure",
        "wait",
    }
