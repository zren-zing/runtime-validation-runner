from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

from rvr_v3.loader import LoadError, load_locators, load_runtime_config, load_scenario
from rvr_v3.models import LocatorSet, RuntimeConfig, Scenario
from rvr_v3.cli import main as cli_main
from rvr_v3.validation import ValidationError, validate_documents


def write_yaml(path: Path, content: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return path


def write_json(path: Path, payload: object) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def write_json_with_bom(path: Path, payload: object) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload), encoding="utf-8-sig")
    return path


def test_loads_scenario_from_automation_root(tmp_path: Path) -> None:
    scenario_path = write_yaml(
        tmp_path / "scenarios" / "checkout.yaml",
        """
apiVersion: rvr.dev/v3
kind: Scenario
metadata:
  name: checkout
steps:
  - action: navigate
    url: https://example.test
""",
    )

    scenario = load_scenario(tmp_path, Path("scenarios/checkout.yaml"))

    assert isinstance(scenario, Scenario)
    assert scenario.path == scenario_path.resolve()
    assert scenario.api_version == "rvr.dev/v3"
    assert scenario.kind == "Scenario"
    assert scenario.metadata == {"name": "checkout"}
    assert scenario.raw["steps"] == [{"action": "navigate", "url": "https://example.test"}]


def test_loads_locators_from_automation_root(tmp_path: Path) -> None:
    locators_path = write_json(
        tmp_path / "locators.json",
        {
            "apiVersion": "rvr.dev/v3",
            "kind": "LocatorSet",
            "metadata": {"name": "main"},
            "locators": {"submit": {"role": "button", "name": "Submit"}},
        },
    )

    locators = load_locators(tmp_path, "locators.json")

    assert isinstance(locators, LocatorSet)
    assert locators.path == locators_path.resolve()
    assert locators.api_version == "rvr.dev/v3"
    assert locators.kind == "LocatorSet"
    assert locators.metadata == {"name": "main"}
    assert locators.raw["locators"]["submit"] == {"role": "button", "name": "Submit"}


def test_loads_bom_prefixed_json_from_automation_root(tmp_path: Path) -> None:
    locators_path = write_json_with_bom(
        tmp_path / "locators.json",
        {
            "apiVersion": "rvr.dev/v3",
            "kind": "LocatorSet",
            "metadata": {"name": "bom"},
            "locators": {},
        },
    )

    locators = load_locators(tmp_path, "locators.json")

    assert locators.path == locators_path.resolve()
    assert locators.api_version == "rvr.dev/v3"
    assert locators.metadata == {"name": "bom"}


def test_loads_runtime_config_from_automation_root(tmp_path: Path) -> None:
    config_path = write_yaml(
        tmp_path / "runtime.yaml",
        """
apiVersion: rvr.dev/v3
kind: RuntimeConfig
metadata:
  env: test
browser:
  headless: true
""",
    )

    runtime_config = load_runtime_config(tmp_path, "runtime.yaml")

    assert isinstance(runtime_config, RuntimeConfig)
    assert runtime_config.path == config_path.resolve()
    assert runtime_config.api_version == "rvr.dev/v3"
    assert runtime_config.kind == "RuntimeConfig"
    assert runtime_config.metadata == {"env": "test"}
    assert runtime_config.raw["browser"] == {"headless": True}


def test_rejects_path_outside_automation_root(tmp_path: Path) -> None:
    outside = write_yaml(
        tmp_path.parent / "outside.yaml",
        """
apiVersion: rvr.dev/v3
kind: Scenario
metadata: {}
""",
    )

    with pytest.raises(LoadError, match="Path escapes automation root: ../outside.yaml"):
        load_scenario(tmp_path, Path("../outside.yaml"))

    outside.unlink()


def test_missing_file_reports_stable_error(tmp_path: Path) -> None:
    with pytest.raises(LoadError, match="File not found: missing.yaml"):
        load_scenario(tmp_path, "missing.yaml")


def test_rejects_non_mapping_metadata_with_stable_error(tmp_path: Path) -> None:
    write_yaml(
        tmp_path / "scenario.yaml",
        """
apiVersion: rvr.dev/v3
kind: Scenario
metadata: []
""",
    )

    with pytest.raises(LoadError, match="Expected metadata mapping: scenario.yaml"):
        load_scenario(tmp_path, "scenario.yaml")


def test_parse_failure_reports_stable_error(tmp_path: Path) -> None:
    write_json(tmp_path / "broken.json", {"apiVersion": "rvr.dev/v3"})
    (tmp_path / "broken.json").write_text('{"apiVersion": ', encoding="utf-8")

    with pytest.raises(LoadError, match="Could not parse file: broken.json"):
        load_locators(tmp_path, "broken.json")


def test_duplicate_yaml_keys_report_stable_error(tmp_path: Path) -> None:
    write_yaml(
        tmp_path / "scenario.yaml",
        """
apiVersion: runtime-validation-runner-v3/v1
kind: Scenario
metadata:
  name: first
  name: second
""",
    )

    with pytest.raises(LoadError, match="Duplicate key in file: scenario.yaml"):
        load_scenario(tmp_path, "scenario.yaml")


def test_duplicate_json_keys_report_stable_error(tmp_path: Path) -> None:
    (tmp_path / "locators.json").write_text(
        """
{
  "apiVersion": "runtime-validation-runner-v3/v1",
  "kind": "LocatorSet",
  "metadata": {
    "name": "first",
    "name": "second"
  },
  "locators": {}
}
""",
        encoding="utf-8",
    )

    with pytest.raises(LoadError, match="Duplicate key in file: locators.json"):
        load_locators(tmp_path, "locators.json")


def test_rejects_non_mapping_document_with_stable_error(tmp_path: Path) -> None:
    write_yaml(
        tmp_path / "list.yaml",
        """
- apiVersion
- rvr.dev/v3
""",
    )

    with pytest.raises(LoadError, match="Expected mapping document: list.yaml"):
        load_scenario(tmp_path, "list.yaml")


def validation_docs(
    tmp_path: Path,
    *,
    scenario_extra: str = "",
    steps: str = """
  - action: wait
    target: page.login
    property: visible
    equals: true
""",
    cleanup: str = "",
    locators_extra: str = "",
    runtime_extra: str = "",
    evidence_mode: str = "redacted-summary",
    pin_sensitive: bool | None = False,
    scenario_review: str = """
    state: generated
    reviewer: generator
""",
    locator_review: str = """
        state: reviewed
        reviewer: reviewer
        reviewStamp:
          reviewedAt: "2026-07-06T00:00:00Z"
          hash: locator-hash
""",
    pin_review: str | None = None,
) -> tuple[Scenario, LocatorSet, RuntimeConfig]:
    if pin_sensitive is None:
        pin_sensitive_line = ""
    else:
        pin_sensitive_line = f"      sensitive: {str(pin_sensitive).lower()}\n"
    pin_review_text = pin_review if pin_review is not None else locator_review
    write_yaml(
        tmp_path / "scenario.yaml",
        f"""
apiVersion: runtime-validation-runner-v3/v1
kind: Scenario
metadata:
  id: TEST-001
  review:
{scenario_review.rstrip()}
{scenario_extra.rstrip()}
steps:
{steps.rstrip()}
{cleanup.rstrip()}
""",
    )
    write_yaml(
        tmp_path / "locators.yaml",
        f"""
apiVersion: runtime-validation-runner-v3/v1
kind: LocatorSet
metadata:
  name: main
locators:
  page.login:
    bridge:
      testId: page.login
      role: page
      page: page.login
      review:
{locator_review.rstrip()}
  login.pin:
    bridge:
      testId: login.pin
      role: input
      page: page.login
{pin_sensitive_line.rstrip()}
      review:
{pin_review_text.rstrip()}
{locators_extra.rstrip()}
""",
    )
    write_yaml(
        tmp_path / "runtime.yaml",
        f"""
apiVersion: runtime-validation-runner-v3/v1
kind: RuntimeConfig
metadata:
  env: test
secrets:
  PIN_CODE:
    env: RVR_PIN_CODE
evidence:
  mode: {evidence_mode}
{runtime_extra.rstrip()}
""",
    )
    return (
        load_scenario(tmp_path, "scenario.yaml"),
        load_locators(tmp_path, "locators.yaml"),
        load_runtime_config(tmp_path, "runtime.yaml"),
    )


def bind_review_stamp_to_current_documents(scenario: Scenario, locators: LocatorSet) -> None:
    review = scenario.metadata["review"]
    review["reviewStamp"]["scenarioHash"] = canonical_digest(
        drop_nested_key(scenario.raw, ("metadata", "review", "reviewStamp"))
    )
    review["reviewStamp"]["locatorHash"] = canonical_digest(locators.raw)


def drop_nested_key(value: Any, path: tuple[str, ...]) -> Any:
    if isinstance(value, list):
        return [drop_nested_key(item, path) for item in value]
    if not isinstance(value, dict):
        return value

    copied: dict[str, Any] = {}
    for key, item in value.items():
        if path and key == path[0]:
            if len(path) == 1:
                continue
            copied[key] = drop_nested_key(item, path[1:])
        else:
            copied[key] = drop_nested_key(item, path)
    return copied


def canonical_digest(value: Any) -> str:
    canonical = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return f"sha256:{hashlib.sha256(canonical.encode('utf-8')).hexdigest()}"


def test_sensitive_locator_requires_secret_ref_even_when_name_is_pin(tmp_path: Path) -> None:
    scenario, locators, runtime_config = validation_docs(
        tmp_path,
        steps="""
  - action: type
    target: login.pin
    value: "123456"
""",
        pin_sensitive=True,
    )

    with pytest.raises(ValidationError, match="Sensitive locator login.pin requires value.secretRef"):
        validate_documents(scenario, locators, runtime_config)


def test_sensitive_secret_ref_rejects_extra_plaintext(tmp_path: Path) -> None:
    scenario, locators, runtime_config = validation_docs(
        tmp_path,
        steps="""
  - action: type
    target: login.pin
    value:
      secretRef: PIN_CODE
      plaintext: "123456"
""",
        pin_sensitive=True,
    )

    with pytest.raises(ValidationError, match="Sensitive locator login.pin value must contain only secretRef"):
        validate_documents(scenario, locators, runtime_config)


def test_missing_secret_ref_in_runtime_config_fails(tmp_path: Path) -> None:
    scenario, locators, runtime_config = validation_docs(
        tmp_path,
        steps="""
  - action: type
    target: login.pin
    value:
      secretRef: MISSING_PIN
""",
        pin_sensitive=True,
    )

    with pytest.raises(ValidationError, match="SecretRef MISSING_PIN is not defined in runtime config secrets"):
        validate_documents(scenario, locators, runtime_config)


def test_input_locator_missing_explicit_sensitive_boolean_fails(tmp_path: Path) -> None:
    scenario, locators, runtime_config = validation_docs(tmp_path, pin_sensitive=None)

    with pytest.raises(ValidationError, match="Input locator login.pin requires bridge.sensitive boolean"):
        validate_documents(scenario, locators, runtime_config)


def test_combobox_locator_missing_explicit_sensitive_boolean_fails(tmp_path: Path) -> None:
    scenario, locators, runtime_config = validation_docs(tmp_path)
    locators.raw["locators"]["login.pin"]["bridge"]["role"] = "combobox"
    locators.raw["locators"]["login.pin"]["bridge"].pop("sensitive")

    with pytest.raises(ValidationError, match="Input locator login.pin requires bridge.sensitive boolean"):
        validate_documents(scenario, locators, runtime_config)


def test_searchbox_locator_missing_explicit_sensitive_boolean_fails(tmp_path: Path) -> None:
    scenario, locators, runtime_config = validation_docs(tmp_path)
    locators.raw["locators"]["login.pin"]["bridge"]["role"] = "searchbox"
    locators.raw["locators"]["login.pin"]["bridge"].pop("sensitive")

    with pytest.raises(ValidationError, match="Input locator login.pin requires bridge.sensitive boolean"):
        validate_documents(scenario, locators, runtime_config)


def test_input_locator_sensitive_false_allows_non_secret_value(tmp_path: Path) -> None:
    scenario, locators, runtime_config = validation_docs(
        tmp_path,
        steps="""
  - action: type
    target: login.pin
    value: public test input
""",
        locators_extra="",
        pin_sensitive=False,
    )
    locators.raw["locators"]["login.pin"]["bridge"]["sensitive"] = False

    result = validate_documents(scenario, locators, runtime_config)

    assert result.ok is True


def test_reviewed_mutating_scenario_cannot_use_generated_locator(tmp_path: Path) -> None:
    scenario, locators, runtime_config = validation_docs(
        tmp_path,
        scenario_review="""
    state: reviewed
    reviewer: reviewer
    reviewStamp:
      reviewedAt: "2026-07-06T00:00:00Z"
      hash: scenario-hash
""",
        steps="""
  - action: click
    target: login.pin
""",
        pin_review="""
        state: generated
        reviewer: generator
""",
    )
    bind_review_stamp_to_current_documents(scenario, locators)

    with pytest.raises(ValidationError, match="Reviewed mutating step 0 target login.pin requires reviewed locator"):
        validate_documents(scenario, locators, runtime_config)


@pytest.mark.parametrize("action", ("toggle", "select", "rightClick", "doubleClick", "drag"))
def test_reviewed_mutating_scenario_cannot_use_generated_locator(
    tmp_path: Path,
    action: str,
) -> None:
    drag_delta = "\n    deltaX: 1\n    deltaY: 0" if action == "drag" else ""
    scenario, locators, runtime_config = validation_docs(
        tmp_path,
        scenario_review="""
    state: reviewed
    reviewer: reviewer
    reviewStamp:
      reviewedAt: "2026-07-06T00:00:00Z"
      hash: scenario-hash
""", steps=f"""
  - action: {action}
    target: login.pin{drag_delta}
""",
        pin_review="""
        state: generated
        reviewer: generator
""",
    )
    locators.raw["locators"]["login.pin"]["bridge"]["sensitive"] = False
    bind_review_stamp_to_current_documents(scenario, locators)

    with pytest.raises(ValidationError, match="Reviewed mutating step 0 target login.pin requires reviewed locator"):
        validate_documents(scenario, locators, runtime_config)


@pytest.mark.parametrize(
    ("delta_lines", "message"),
    (
        ("    deltaX: 0\n    deltaY: 0", "drag requires a non-zero delta"),
        ("    deltaX: true\n    deltaY: 1", "drag deltaX must be a finite number"),
        ("    deltaX: .inf\n    deltaY: 1", "drag deltaX must be a finite number"),
        ("    deltaX: 1", "drag requires deltaX and deltaY"),
    ),
)
def test_drag_step_rejects_invalid_delta(
    tmp_path: Path,
    delta_lines: str,
    message: str,
) -> None:
    scenario, locators, runtime_config = validation_docs(
        tmp_path,
        steps=f"""
  - action: drag
    target: login.pin
{delta_lines}
""",
    )

    with pytest.raises(ValidationError, match=message):
        validate_documents(scenario, locators, runtime_config)


def test_drag_step_accepts_non_zero_finite_delta(tmp_path: Path) -> None:
    scenario, locators, runtime_config = validation_docs(
        tmp_path,
        steps="""
  - action: drag
    target: login.pin
    deltaX: 120
    deltaY: -4.5
""",
    )

    result = validate_documents(scenario, locators, runtime_config)

    assert result.ok is True


def test_write_scenario_requires_test_data_ownership(tmp_path: Path) -> None:
    scenario, locators, runtime_config = validation_docs(
        tmp_path,
        steps="""
  - action: type
    target: login.pin
    value: rvr-v3-record
    writes: true
""",
        cleanup="""
cleanup:
  - action: assert_not_exists
    target: login.pin
""",
    )

    with pytest.raises(ValidationError, match="Write scenario requires testData.ownership.prefix"):
        validate_documents(scenario, locators, runtime_config)


def test_write_scenario_requires_cleanup_or_final_state_assertion(tmp_path: Path) -> None:
    scenario, locators, runtime_config = validation_docs(
        tmp_path,
        scenario_extra="""
testData:
  ownership:
    prefix: rvr-v3-${runId}
""",
        steps="""
  - action: type
    target: login.pin
    value: rvr-v3-record
    writes: true
""",
    )

    with pytest.raises(ValidationError, match="Write scenario requires cleanup or final-state assertion"):
        validate_documents(scenario, locators, runtime_config)


def test_write_scenario_with_inert_cleanup_requires_meaningful_cleanup_or_final_state_assertion(tmp_path: Path) -> None:
    scenario, locators, runtime_config = validation_docs(
        tmp_path,
        scenario_extra="""
testData:
  ownership:
    prefix: rvr-v3-${runId}
""",
        steps="""
  - action: type
    target: login.pin
    value: rvr-v3-record
    writes: true
""",
        cleanup="""
cleanup:
  - action: wait
    target: page.login
""",
    )

    with pytest.raises(ValidationError, match="Write scenario requires cleanup or final-state assertion"):
        validate_documents(scenario, locators, runtime_config)


def test_write_scenario_rejects_not_found_ok_as_only_cleanup_success(tmp_path: Path) -> None:
    scenario, locators, runtime_config = validation_docs(
        tmp_path,
        scenario_extra="""
testData:
  ownership:
    prefix: owned-
""",
        steps="""
  - action: type
    target: login.pin
    value: owned-record
    writes: true
""",
        cleanup="""
cleanup:
  - action: delete_if_exists
    target: login.pin
    match:
      name: owned-record
    notFoundOk: true
""",
    )

    with pytest.raises(ValidationError, match="Write scenario requires cleanup or final-state assertion"):
        validate_documents(scenario, locators, runtime_config)


def test_cleanup_delete_if_exists_allowed_only_in_cleanup_block(tmp_path: Path) -> None:
    scenario, locators, runtime_config = validation_docs(
        tmp_path,
        scenario_extra="""
testData:
  ownership:
    prefix: rvr-v3-${runId}
""",
        steps="""
  - action: delete_if_exists
    target: login.pin
    match:
      name: ${testData.recordName}
""",
    )

    with pytest.raises(ValidationError, match="delete_if_exists is allowed only in cleanup"):
        validate_documents(scenario, locators, runtime_config)


def test_cleanup_delete_requires_owned_test_data_predicate(tmp_path: Path) -> None:
    scenario, locators, runtime_config = validation_docs(
        tmp_path,
        scenario_extra="""
testData:
  ownership:
    prefix: rvr-v3-${runId}
""",
        cleanup="""
cleanup:
  - action: delete_if_exists
    target: login.pin
    match:
      name: external-record
    notFoundOk: true
""",
    )

    with pytest.raises(ValidationError, match="cleanup delete_if_exists requires scenario-owned match value"):
        validate_documents(scenario, locators, runtime_config)


def test_cleanup_delete_rejects_arbitrary_test_data_placeholder(tmp_path: Path) -> None:
    scenario, locators, runtime_config = validation_docs(
        tmp_path,
        scenario_extra="""
testData:
  ownership:
    prefix: owned-
  externalName: victim-record
""",
        cleanup="""
cleanup:
  - action: delete_if_exists
    target: login.pin
    match:
      name: ${testData.externalName}
    notFoundOk: true
""",
    )

    with pytest.raises(ValidationError, match="cleanup delete_if_exists requires scenario-owned match value"):
        validate_documents(scenario, locators, runtime_config)


@pytest.mark.parametrize("owned_match", ("${testData.ownership.prefix}", "owned-record"))
def test_cleanup_delete_accepts_owned_prefix_match(tmp_path: Path, owned_match: str) -> None:
    scenario, locators, runtime_config = validation_docs(
        tmp_path,
        scenario_extra="""
testData:
  ownership:
    prefix: owned-
""",
        cleanup=f"""
cleanup:
  - action: delete_if_exists
    target: login.pin
    match:
      name: {owned_match}
    notFoundOk: true
    postCleanupAssertion:
      target: login.pin
      property: visible
      equals: false
    """,
    )

    result = validate_documents(scenario, locators, runtime_config)

    assert result.ok is True


def test_cleanup_delete_accepts_declared_generated_match(tmp_path: Path) -> None:
    scenario, locators, runtime_config = validation_docs(
        tmp_path,
        scenario_extra="""
testData:
  ownership:
    prefix: owned-
  generated:
    recordName:
      stem: record
""",
        cleanup="""
cleanup:
  - action: delete_if_exists
    target: login.pin
    match:
      name: ${testData.recordName}
    notFoundOk: true
    postCleanupAssertion:
      target: login.pin
      property: visible
      equals: false
""",
    )

    result = validate_documents(scenario, locators, runtime_config)

    assert result.ok is True


def test_generated_value_reference_requires_declared_key(tmp_path: Path) -> None:
    scenario, locators, runtime_config = validation_docs(
        tmp_path,
        scenario_extra="""
testData:
  ownership:
    prefix: owned-
  generated:
    recordName:
      stem: record
finalStateAssertions:
  - target: login.pin
    property: visible
    equals: false
""",
        steps="""
  - action: type
    target: login.pin
    value:
      generatedRef: missing
""",
    )

    with pytest.raises(ValidationError, match="Unknown generated test data reference: missing"):
        validate_documents(scenario, locators, runtime_config)


def test_generated_template_reference_requires_declared_key(tmp_path: Path) -> None:
    scenario, locators, runtime_config = validation_docs(
        tmp_path,
        scenario_extra="""
testData:
  ownership:
    prefix: owned-
  generated:
    recordName:
      stem: record
finalStateAssertions:
  - target: login.pin
    property: visible
    equals: false
""",
    )
    locators.raw["locators"]["login.pin"]["bridge"]["testId"] = "${testData.missing}"

    with pytest.raises(ValidationError, match="Unknown generated test data reference: missing"):
        validate_documents(scenario, locators, runtime_config)


@pytest.mark.parametrize(
    ("owned_match", "expected_error"),
    (
        ("owned-${testData.externalName}", "cleanup delete_if_exists requires scenario-owned match value"),
        ("owned-", "cleanup delete_if_exists requires scenario-owned match value"),
    ),
)
def test_cleanup_delete_rejects_composite_or_bare_ownership_prefix(
    tmp_path: Path,
    owned_match: str,
    expected_error: str,
) -> None:
    scenario, locators, runtime_config = validation_docs(
        tmp_path,
        scenario_extra="""
testData:
  ownership:
    prefix: owned-
  externalName: victim-record
""",
        cleanup=f"""
cleanup:
  - action: delete_if_exists
    target: login.pin
    match:
      name: {owned_match}
    notFoundOk: true
""",
    )

    with pytest.raises(ValidationError, match=expected_error):
        validate_documents(scenario, locators, runtime_config)


def test_cleanup_delete_rejects_scalar_assertion_postcondition(tmp_path: Path) -> None:
    scenario, locators, runtime_config = validation_docs(
        tmp_path,
        scenario_extra="""
testData:
  ownership:
    prefix: owned-
""",
        cleanup="""
cleanup:
  - action: delete_if_exists
    target: login.pin
    match:
      name: owned-record
    assertion: bogus
""",
    )

    with pytest.raises(ValidationError, match="cleanup delete_if_exists requires post-cleanup assertion or not-found success"):
        validate_documents(scenario, locators, runtime_config)


def test_cleanup_delete_rejects_unsupported_assertion_shape(tmp_path: Path) -> None:
    scenario, locators, runtime_config = validation_docs(
        tmp_path,
        scenario_extra="""
testData:
  ownership:
    prefix: owned-
""",
        cleanup="""
cleanup:
  - action: delete_if_exists
    target: login.pin
    match:
      name: owned-record
    assertion:
      type: not_exists
""",
    )

    with pytest.raises(ValidationError, match="Malformed cleanup assertion"):
        validate_documents(scenario, locators, runtime_config)


@pytest.mark.parametrize("assertion_key", ("assertion", "postCleanupAssertion", "postcondition"))
def test_cleanup_delete_rejects_unsupported_assertion_property(
    tmp_path: Path,
    assertion_key: str,
) -> None:
    scenario, locators, runtime_config = validation_docs(
        tmp_path,
        scenario_extra="""
testData:
  ownership:
    prefix: owned-
""",
        cleanup=f"""
cleanup:
  - action: delete_if_exists
    target: login.pin
    match:
      name: owned-record
    {assertion_key}:
      target: login.pin
      property: objectName
      equals: false
""",
    )

    with pytest.raises(ValidationError, match="Property objectName is not supported in cleanup assertion"):
        validate_documents(scenario, locators, runtime_config)


def test_cleanup_delete_accepts_focused_assertion_property(tmp_path: Path) -> None:
    scenario, locators, runtime_config = validation_docs(
        tmp_path,
        scenario_extra="""
testData:
  ownership:
    prefix: owned-
""",
        cleanup="""
cleanup:
  - action: delete_if_exists
    target: login.pin
    match:
      name: owned-record
    assertion:
      target: login.pin
      property: focused
      equals: false
""",
    )

    result = validate_documents(scenario, locators, runtime_config)

    assert result.ok is True


def test_final_state_assertion_accepts_focused_property(tmp_path: Path) -> None:
    scenario, locators, runtime_config = validation_docs(
        tmp_path,
        scenario_extra="""
finalStateAssertions:
  - target: login.pin
    property: focused
    equals: false
""",
    )

    result = validate_documents(scenario, locators, runtime_config)

    assert result.ok is True


def test_step_postcondition_accepts_focused_property(tmp_path: Path) -> None:
    scenario, locators, runtime_config = validation_docs(
        tmp_path,
        steps="""
  - action: wait
    target: login.pin
    postcondition:
      target: login.pin
      property: focused
      equals: false
""",
    )

    result = validate_documents(scenario, locators, runtime_config)

    assert result.ok is True


def test_ensure_rejects_unrestricted_when_false_branch(tmp_path: Path) -> None:
    scenario, locators, runtime_config = validation_docs(
        tmp_path,
        steps="""
  - action: ensure
    target: login.pin
    property: visible
    equals: true
    whenFalse:
      action: toggle
      target: login.pin
""",
    )

    with pytest.raises(
        ValidationError,
        match="ensure whenFalse must contain only click action and target",
    ):
        validate_documents(scenario, locators, runtime_config)


def test_invalid_review_metadata_fails(tmp_path: Path) -> None:
    scenario, locators, runtime_config = validation_docs(
        tmp_path,
        scenario_review="""
    state: approved
    reviewer: reviewer
""",
    )

    with pytest.raises(ValidationError, match="Invalid scenario review.state: approved"):
        validate_documents(scenario, locators, runtime_config)


def test_evidence_policy_must_use_redacted_summary(tmp_path: Path) -> None:
    scenario, locators, runtime_config = validation_docs(tmp_path, evidence_mode="raw")

    with pytest.raises(ValidationError, match="Runtime config evidence.mode must be redacted-summary"):
        validate_documents(scenario, locators, runtime_config)


def test_runtime_log_sources_require_explicit_source_kind(tmp_path: Path) -> None:
    scenario, locators, runtime_config = validation_docs(
        tmp_path,
        runtime_extra="""
  logs:
    tailLines: 200
    sources:
      - name: app
        path: logs/app.log
        glob: logs/*.log
""",
    )

    with pytest.raises(
        ValidationError,
        match="Runtime config evidence.logs.sources\\[0\\] must define exactly one of path, pathEnv, glob, globEnv, or bridge",
    ):
        validate_documents(scenario, locators, runtime_config)


def test_runtime_log_sources_accept_file_glob_and_bridge_sources(tmp_path: Path) -> None:
    scenario, locators, runtime_config = validation_docs(
        tmp_path,
        runtime_extra="""
  logs:
    tailLines: 200
    rootEnv: RVR_CLIENT_LOG_ROOT
    sources:
      - name: app
        path: logs/app.log
      - name: rotated
        glob: logs/app-*.log
      - name: app-from-env
        pathEnv: RVR_APP_LOG_PATH
      - name: rotated-from-env
        globEnv: RVR_APP_LOG_GLOB
      - name: bridge
        bridge: true
""",
    )

    result = validate_documents(scenario, locators, runtime_config)

    assert result.ok is True


def test_runtime_log_sources_reject_multiple_log_roots(tmp_path: Path) -> None:
    scenario, locators, runtime_config = validation_docs(
        tmp_path,
        runtime_extra="""
  logs:
    root: logs
    rootEnv: RVR_CLIENT_LOG_ROOT
    sources:
      - name: app
        path: app.log
""",
    )

    with pytest.raises(ValidationError, match="Runtime config evidence.logs must define at most one of root or rootEnv"):
        validate_documents(scenario, locators, runtime_config)


@pytest.mark.parametrize(
    "runtime_extra",
    [
        """
  logs:
    rootEnv: INVALID-ROOT-ENV
""",
        """
  logs:
    sources:
      - pathEnv: INVALID-PATH-ENV
""",
        """
  logs:
    sources:
      - globEnv: INVALID-GLOB-ENV
""",
    ],
)
def test_runtime_log_sources_reject_invalid_environment_names(tmp_path: Path, runtime_extra: str) -> None:
    scenario, locators, runtime_config = validation_docs(tmp_path, runtime_extra=runtime_extra)

    with pytest.raises(ValidationError, match="must be a valid environment variable name"):
        validate_documents(scenario, locators, runtime_config)


def test_runtime_config_accepts_env_file_and_bridge_defaults(tmp_path: Path) -> None:
    scenario, locators, runtime_config = validation_docs(
        tmp_path,
        runtime_extra="""
envFile: .env
bridge:
  url: ws://127.0.0.1:17345
  tokenEnv: RVR_V3_BRIDGE_TOKEN
  bridgeSessionId: session-live
  windowBinding: window-live
""",
    )

    result = validate_documents(scenario, locators, runtime_config)

    assert result.ok is True


def test_runtime_config_rejects_invalid_env_file_and_bridge_defaults(tmp_path: Path) -> None:
    scenario, locators, runtime_config = validation_docs(
        tmp_path,
        runtime_extra="""
envFile:
  path: .env
bridge:
  url: 17345
  tokenEnv: RVR_V3_BRIDGE_TOKEN
""",
    )

    with pytest.raises(ValidationError, match="Runtime config envFile must be a string"):
        validate_documents(scenario, locators, runtime_config)


def test_manual_review_state_without_review_stamp_fails(tmp_path: Path) -> None:
    scenario, locators, runtime_config = validation_docs(
        tmp_path,
        scenario_review="""
    state: reviewed
    reviewer: reviewer
""",
    )

    with pytest.raises(ValidationError, match="Reviewed scenario requires reviewedAt or review stamp"):
        validate_documents(scenario, locators, runtime_config)


def test_manual_review_state_with_top_level_reviewed_at_without_review_stamp_fails(tmp_path: Path) -> None:
    scenario, locators, runtime_config = validation_docs(
        tmp_path,
        scenario_review="""
    state: reviewed
    reviewer: reviewer
    reviewedAt: "2026-07-06T00:00:00Z"
""",
    )

    with pytest.raises(ValidationError, match="Reviewed scenario requires reviewedAt or review stamp"):
        validate_documents(scenario, locators, runtime_config)


def test_manual_review_state_with_structured_review_stamp_passes(tmp_path: Path) -> None:
    scenario, locators, runtime_config = validation_docs(
        tmp_path,
        scenario_review="""
    state: reviewed
    reviewer: reviewer
    reviewStamp:
      reviewedAt: "2026-07-06T00:00:00Z"
      hash: scenario-hash
""",
    )
    bind_review_stamp_to_current_documents(scenario, locators)

    result = validate_documents(scenario, locators, runtime_config)

    assert result.ok is True


def test_reviewed_scenario_rejects_review_stamp_not_bound_to_current_documents(tmp_path: Path) -> None:
    scenario, locators, runtime_config = validation_docs(
        tmp_path,
        scenario_review="""
    state: reviewed
    reviewer: reviewer
    reviewStamp:
      reviewedAt: "2026-07-06T00:00:00Z"
      scenarioHash: forged-scenario-hash
      locatorHash: forged-locator-hash
""",
    )

    with pytest.raises(ValidationError, match="Reviewed scenario review stamp does not match current documents"):
        validate_documents(scenario, locators, runtime_config)


def test_manual_review_state_with_review_stamp_id_only_binding_fails(tmp_path: Path) -> None:
    scenario, locators, runtime_config = validation_docs(
        tmp_path,
        scenario_review="""
    state: reviewed
    reviewer: reviewer
    reviewStamp:
      reviewedAt: "2026-07-06T00:00:00Z"
      id: forged-id
""",
    )

    with pytest.raises(ValidationError, match="Reviewed scenario requires reviewedAt or review stamp"):
        validate_documents(scenario, locators, runtime_config)


def test_manual_review_state_with_bogus_proof_metadata_fails(tmp_path: Path) -> None:
    scenario, locators, runtime_config = validation_docs(
        tmp_path,
        scenario_review="""
    state: reviewed
    reviewer: reviewer
    proofMode: manual
    stamp: trust-me
""",
    )

    with pytest.raises(ValidationError, match="Reviewed scenario requires reviewedAt or review stamp"):
        validate_documents(scenario, locators, runtime_config)


def test_manual_review_state_with_reviewer_only_review_stamp_fails(tmp_path: Path) -> None:
    scenario, locators, runtime_config = validation_docs(
        tmp_path,
        scenario_review="""
    state: reviewed
    reviewer: alice
    reviewStamp:
      reviewer: alice
""",
    )

    with pytest.raises(ValidationError, match="Reviewed scenario requires reviewedAt or review stamp"):
        validate_documents(scenario, locators, runtime_config)


def test_malformed_steps_fails_with_stable_error(tmp_path: Path) -> None:
    scenario, locators, runtime_config = validation_docs(tmp_path, steps="  action: wait")

    with pytest.raises(ValidationError, match="Expected steps list"):
        validate_documents(scenario, locators, runtime_config)


def test_malformed_cleanup_does_not_satisfy_write_policy(tmp_path: Path) -> None:
    scenario, locators, runtime_config = validation_docs(
        tmp_path,
        scenario_extra="""
testData:
  ownership:
    prefix: rvr-v3-${runId}
""",
        steps="""
  - action: type
    target: login.pin
    value: rvr-v3-record
    writes: true
""",
        cleanup="""
cleanup:
  action: delete_if_exists
""",
    )

    with pytest.raises(ValidationError, match="Expected cleanup list"):
        validate_documents(scenario, locators, runtime_config)


def test_malformed_cleanup_item_fails_with_block_and_index(tmp_path: Path) -> None:
    scenario, locators, runtime_config = validation_docs(
        tmp_path,
        cleanup="""
cleanup:
  - not-a-mapping
""",
    )

    with pytest.raises(ValidationError, match=r"Expected cleanup\[0\] mapping"):
        validate_documents(scenario, locators, runtime_config)


def test_malformed_locator_entry_fails(tmp_path: Path) -> None:
    scenario, locators, runtime_config = validation_docs(
        tmp_path,
        locators_extra="""
  broken.locator: []
""",
    )

    with pytest.raises(ValidationError, match="Expected locator broken.locator mapping"):
        validate_documents(scenario, locators, runtime_config)


def test_missing_target_locator_fails_for_targeted_action(tmp_path: Path) -> None:
    scenario, locators, runtime_config = validation_docs(
        tmp_path,
        steps="""
  - action: click
    target: missing.button
""",
    )

    with pytest.raises(ValidationError, match="Step 0 target missing.button is not defined in locators"):
        validate_documents(scenario, locators, runtime_config)


def test_cli_validate_malformed_input_exits_nonzero(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    validation_docs(tmp_path, steps="  action: wait")

    exit_code = cli_main(
        [
            "validate",
            "--automation-root",
            str(tmp_path),
            "--scenario",
            "scenario.yaml",
            "--locators",
            "locators.yaml",
            "--runtime-config",
            "runtime.yaml",
        ]
    )
    captured = capsys.readouterr()

    assert exit_code == 1
    assert "Validation failed: Expected steps list" in captured.err
