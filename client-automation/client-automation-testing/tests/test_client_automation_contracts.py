from __future__ import annotations

import sys
from pathlib import Path

import pytest


SKILL_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = SKILL_ROOT.parent
for module_name in list(sys.modules):
    if module_name == "scripts" or module_name.startswith("scripts."):
        del sys.modules[module_name]
for skill_name in ("client-automation-testing", "client-automation-mapper", "runtime-validation-runner-v2"):
    skill_path = str(REPO_ROOT / skill_name)
    sys.path[:] = [path for path in sys.path if path != skill_path]
sys.path.insert(0, str(SKILL_ROOT))
from scripts.client_automation_contracts import (
    ArtifactKind,
    ArtifactClassification,
    Bounds,
    CoverageSnapshot,
    FallbackBaseline,
    FallbackBaselineEntry,
    FlowReviewState,
    FlowSet,
    FlowDefinition,
    FlowStepDefinition,
    LocatorSet,
    LocatorLaneDefinition,
    LocatorLaneReview,
    ReviewState,
    ScenarioDefinitionV1,
    ScenarioFlowDefinition,
    Waiver,
    WindowBinding,
    artifact_default_classification,
    compile_dry_run,
    compute_source_hashes,
    declared_driver_names,
    driver_supports_action,
    load_flow_set_yaml,
    load_locator_set_yaml,
    load_scenario_yaml,
    validate_driver_action,
)


def test_declared_drivers_include_reviewed_pointer_fallback() -> None:
    assert declared_driver_names() == ("uia", "vision", "pointer")


@pytest.mark.parametrize("action", ["click", "fill", "invoke", "drag", "type"])
def test_vision_rejects_mutating_actions(action: str) -> None:
    assert not driver_supports_action("vision", action)

    with pytest.raises(ValueError, match=f"Driver 'vision' does not support action '{action}'"):
        validate_driver_action("vision", action)


def test_right_click_and_double_click_are_uia_actions() -> None:
    assert driver_supports_action("uia", "right_click")
    assert driver_supports_action("uia", "double_click")


def test_vision_cannot_perform_physical_input_actions() -> None:
    assert not driver_supports_action("vision", "right_click")
    assert not driver_supports_action("vision", "double_click")


def test_pointer_supports_reviewed_physical_fallback_actions() -> None:
    for action in ("click", "fill", "type", "drag", "right_click", "double_click"):
        assert driver_supports_action("pointer", action)

    for action in ("wait", "assert", "read", "screenshot"):
        assert not driver_supports_action("pointer", action)


def test_parse_right_click_and_double_click_steps() -> None:
    right_click = FlowStepDefinition(stepId="open-menu", action="right_click", target="device-node", via="uia")
    double_click = FlowStepDefinition(stepId="open-item", action="double_click", target="device-node", via="uia")

    assert right_click.action == "right_click"
    assert double_click.action == "double_click"


@pytest.mark.parametrize("action", ["wait", "assert", "screenshot"])
def test_vision_accepts_visual_proof_actions(action: str) -> None:
    assert validate_driver_action("vision", action) == action


def test_vision_rejects_generic_read_action() -> None:
    assert not driver_supports_action("vision", "read")

    with pytest.raises(ValueError, match="Driver 'vision' does not support action 'read'"):
        validate_driver_action("vision", "read")


@pytest.mark.parametrize("action", ["click", "fill", "invoke", "drag", "type"])
def test_uia_accepts_interactive_actions(action: str) -> None:
    assert validate_driver_action("uia", action) == action


@pytest.mark.parametrize("action", ["wait", "assert", "read", "screenshot"])
def test_uia_accepts_non_mutating_actions(action: str) -> None:
    assert validate_driver_action("uia", action) == action


def test_lane_review_states_are_independent() -> None:
    review = LocatorLaneReview(uia=ReviewState.REVIEWED)

    assert review.is_uia_reviewed()
    assert not review.is_vision_reviewed()


def test_flow_review_state_treats_reviewed_and_ci_approved_as_reviewed() -> None:
    assert not FlowReviewState().is_reviewed()
    assert FlowReviewState(state=ReviewState.VALIDATED).is_reviewed() is False
    assert FlowReviewState(state=ReviewState.REVIEWED).is_reviewed()
    assert FlowReviewState(state=ReviewState.CI_APPROVED).is_reviewed()


def test_flow_step_definition_keeps_via_and_fallback_via() -> None:
    step = FlowStepDefinition(
        stepId="submit",
        action="assert",
        target="submit-button",
        via="uia",
        fallbackVia="vision",
        params={"timeoutMs": 500},
    )

    assert step.via == "uia"
    assert step.fallbackVia == "vision"


def test_locator_lane_definition_rejects_unknown_driver() -> None:
    with pytest.raises(ValueError, match="Unknown driver 'custom'"):
        LocatorLaneDefinition(
            lane="primary",
            driver="custom",
            target="submit-button",
        )


def test_flow_step_definition_rejects_unknown_via_driver() -> None:
    with pytest.raises(ValueError, match="Unknown driver 'custom'"):
        FlowStepDefinition(stepId="submit", action="click", via="custom")


@pytest.mark.parametrize("action", ["click", "fill"])
def test_flow_step_definition_rejects_mutating_action_via_vision(action: str) -> None:
    with pytest.raises(ValueError, match=f"Driver 'vision' does not support action '{action}'"):
        FlowStepDefinition(stepId="submit", action=action, via="vision")


@pytest.mark.parametrize("action", ["click", "fill"])
def test_flow_step_definition_rejects_mutating_action_fallback_via_vision(action: str) -> None:
    with pytest.raises(ValueError, match=f"Driver 'vision' does not support action '{action}'"):
        FlowStepDefinition(stepId="submit", action=action, via="uia", fallbackVia="vision")


def test_flow_step_definition_accepts_visual_proof_fallback_via_vision() -> None:
    step = FlowStepDefinition(stepId="ready", action="assert", via="uia", fallbackVia="vision")

    assert step.via == "uia"
    assert step.fallbackVia == "vision"


def test_flow_step_definition_accepts_pointer_fallback_but_rejects_pointer_primary() -> None:
    step = FlowStepDefinition(stepId="press", action="click", target="submit-button", fallbackVia="pointer")

    assert step.fallbackVia == "pointer"
    with pytest.raises(ValueError, match="fallback-only"):
        FlowStepDefinition(stepId="press", action="click", target="submit-button", via="pointer")


def test_window_binding_identity_includes_freshness_fields() -> None:
    binding = _window_binding()

    assert binding.identity_key() == (
        "client-automation-contracts.v1",
        "binding-1",
        100,
        "0xabc",
        "Window",
        "root-a",
        (0, 0, 800, 600),
        "2026-01-01T00:00:00Z",
    )
    assert binding.identity_key() != _window_binding(processId=101).identity_key()
    assert binding.identity_key() != _window_binding(windowHandle="0xdef").identity_key()
    assert binding.identity_key() != _window_binding(windowTitle="Window 2").identity_key()
    assert binding.identity_key() != _window_binding(rootAutomationFingerprint="root-b").identity_key()
    assert binding.identity_key() != _window_binding(bounds=Bounds(1, 0, 800, 600)).identity_key()
    assert binding.identity_key() != _window_binding(capturedAt="2026-01-01T00:00:01Z").identity_key()


def test_coverage_snapshot_freshness_passes_for_exact_inputs() -> None:
    snapshot = _coverage_snapshot()

    assert snapshot.is_fresh_for(
        apiVersion="client-automation-contracts.v1",
        windowBindingId="binding-1",
        windowBinding=_window_binding(),
        sourceHashes={"map.yaml": "sha256:a"},
        discoveryFingerprint="discovery-a",
        variantProfile="default",
    )


def test_coverage_snapshot_copies_mutable_inputs() -> None:
    source_hashes = {"map.yaml": "sha256:a"}
    entries = [{"target": "submit-button"}]
    snapshot = CoverageSnapshot(
        apiVersion="client-automation-contracts.v1",
        snapshotId="snapshot-1",
        windowBindingId="binding-1",
        windowBinding=_window_binding(),
        sourceHashes=source_hashes,
        discoveryFingerprint="discovery-a",
        createdAt="2026-01-01T00:00:00Z",
        entries=entries,
        variantProfile="default",
    )

    source_hashes["map.yaml"] = "sha256:b"
    entries.append({"target": "cancel-button"})

    assert dict(snapshot.sourceHashes) == {"map.yaml": "sha256:a"}
    assert snapshot.entries == ({"target": "submit-button"},)
    with pytest.raises(TypeError):
        snapshot.sourceHashes["other.yaml"] = "sha256:c"


def test_coverage_snapshot_recursively_freezes_nested_entries() -> None:
    entries = [
        {
            "target": "submit-button",
            "matches": [{"name": "Submit"}],
            "states": {"enabled", "visible"},
        }
    ]
    snapshot = CoverageSnapshot(
        apiVersion="client-automation-contracts.v1",
        snapshotId="snapshot-1",
        windowBindingId="binding-1",
        windowBinding=_window_binding(),
        sourceHashes={"map.yaml": "sha256:a"},
        discoveryFingerprint="discovery-a",
        createdAt="2026-01-01T00:00:00Z",
        entries=entries,
        variantProfile="default",
    )

    entries[0]["target"] = "cancel-button"
    entries[0]["matches"][0]["name"] = "Cancel"
    entries[0]["matches"].append({"name": "Extra"})
    entries[0]["states"].add("focused")

    frozen_entry = snapshot.entries[0]
    assert frozen_entry["target"] == "submit-button"
    assert frozen_entry["matches"] == ({"name": "Submit"},)
    assert frozen_entry["states"] == ("enabled", "visible")
    with pytest.raises(TypeError):
        frozen_entry["target"] = "other"
    with pytest.raises(TypeError):
        frozen_entry["matches"][0]["name"] = "Other"


@pytest.mark.parametrize(
    "changes",
    [
        {"sourceHashes": {"map.yaml": "sha256:b"}},
        {"discoveryFingerprint": "discovery-b"},
        {"windowBindingId": "binding-2"},
        {"windowBindingChanges": {"processId": 101}},
        {"windowBindingChanges": {"windowHandle": "0xdef"}},
        {"windowBindingChanges": {"windowTitle": "Window 2"}},
        {"windowBindingChanges": {"rootAutomationFingerprint": "root-b"}},
        {"windowBindingChanges": {"bounds": Bounds(1, 0, 800, 600)}},
        {"windowBindingChanges": {"capturedAt": "2026-01-01T00:00:01Z"}},
        {"variantProfile": "compact"},
        {"apiVersion": "client-automation-contracts.v2"},
    ],
)
def test_coverage_snapshot_freshness_fails_for_stale_inputs(changes: dict[str, object]) -> None:
    snapshot = _coverage_snapshot()
    inputs: dict[str, object] = {
        "apiVersion": "client-automation-contracts.v1",
        "windowBindingId": "binding-1",
        "windowBinding": _window_binding(),
        "sourceHashes": {"map.yaml": "sha256:a"},
        "discoveryFingerprint": "discovery-a",
        "variantProfile": "default",
    }
    if "windowBindingChanges" in changes:
        inputs["windowBinding"] = _window_binding(**changes.pop("windowBindingChanges"))
    inputs.update(changes)

    assert not snapshot.is_fresh_for(**inputs)


def test_coverage_snapshot_validate_fresh_for_raises_for_stale_inputs() -> None:
    snapshot = _coverage_snapshot()

    with pytest.raises(ValueError, match="Coverage snapshot is stale"):
        snapshot.validate_fresh_for(
            apiVersion="client-automation-contracts.v1",
            windowBindingId="binding-1",
            windowBinding=_window_binding(windowTitle="Window 2"),
            sourceHashes={"map.yaml": "sha256:a"},
            discoveryFingerprint="discovery-a",
            variantProfile="default",
        )


def test_baseline_identity_key_includes_variant_target_gap_and_fallback() -> None:
    baseline = FallbackBaselineEntry(
        scenario="login",
        stepId="submit",
        variantProfile="default",
        target="submit-button",
        gap="missing-invoke",
        fallbackDriver="vision",
    )

    assert baseline.identity_key() == (
        "login",
        "submit",
        "default",
        "submit-button",
        "missing-invoke",
        "vision",
    )
    assert baseline.identity_key() != FallbackBaselineEntry(
        scenario="login",
        stepId="submit",
        variantProfile="default",
        target="submit-button-alt",
        gap="missing-invoke",
        fallbackDriver="vision",
    ).identity_key()
    assert baseline.identity_key() != FallbackBaselineEntry(
        scenario="login",
        stepId="submit",
        variantProfile="default",
        target="submit-button",
        gap="missing-name",
        fallbackDriver="vision",
    ).identity_key()
    assert baseline.identity_key() != FallbackBaselineEntry(
        scenario="login",
        stepId="submit",
        variantProfile="default",
        target="submit-button",
        gap="missing-invoke",
        fallbackDriver="uia",
    ).identity_key()


def test_locator_lane_definition_copies_mutable_selectors() -> None:
    selectors = {"automationId": "submit"}
    lane = LocatorLaneDefinition(
        lane="primary",
        driver="uia",
        target="submit-button",
        selectors=selectors,
    )

    selectors["automationId"] = "cancel"

    assert dict(lane.selectors) == {"automationId": "submit"}
    with pytest.raises(TypeError):
        lane.selectors["name"] = "Submit"


def test_locator_lane_definition_recursively_freezes_nested_selectors() -> None:
    selectors = {
        "primary": {"automationId": "submit"},
        "candidates": [{"name": "Submit"}],
    }
    lane = LocatorLaneDefinition(
        lane="primary",
        driver="uia",
        target="submit-button",
        selectors=selectors,
    )

    selectors["primary"]["automationId"] = "cancel"
    selectors["candidates"][0]["name"] = "Cancel"
    selectors["candidates"].append({"name": "Extra"})

    assert lane.selectors["primary"]["automationId"] == "submit"
    assert lane.selectors["candidates"] == ({"name": "Submit"},)
    with pytest.raises(TypeError):
        lane.selectors["primary"]["automationId"] = "other"
    with pytest.raises(TypeError):
        lane.selectors["candidates"][0]["name"] = "Other"


def test_flow_step_definition_copies_mutable_params() -> None:
    params = {"timeoutMs": 500}
    step = FlowStepDefinition(
        stepId="ready",
        action="assert",
        via="vision",
        params=params,
    )

    params["timeoutMs"] = 1000

    assert dict(step.params) == {"timeoutMs": 500}
    with pytest.raises(TypeError):
        step.params["pollMs"] = 100


def test_flow_step_definition_recursively_freezes_nested_params() -> None:
    params = {
        "proof": {"kind": "screenshot"},
        "regions": [{"name": "main"}],
    }
    step = FlowStepDefinition(
        stepId="ready",
        action="assert",
        via="vision",
        params=params,
    )

    params["proof"]["kind"] = "ocr"
    params["regions"][0]["name"] = "secondary"
    params["regions"].append({"name": "extra"})

    assert step.params["proof"]["kind"] == "screenshot"
    assert step.params["regions"] == ({"name": "main"},)
    with pytest.raises(TypeError):
        step.params["proof"]["kind"] = "other"
    with pytest.raises(TypeError):
        step.params["regions"][0]["name"] = "Other"


def test_fallback_baseline_returns_entry_identity_keys() -> None:
    first = FallbackBaselineEntry(
        scenario="login",
        stepId="submit",
        variantProfile="default",
        target="submit-button",
        gap="missing-invoke",
        fallbackDriver="vision",
    )
    second = FallbackBaselineEntry(
        scenario="login",
        stepId="cancel",
        variantProfile="compact",
        target="cancel-button",
        gap="missing-bounds",
        fallbackDriver="uia",
    )

    baseline = FallbackBaseline(entries=(first, second))

    assert baseline.identity_keys() == (first.identity_key(), second.identity_key())


def test_fallback_baseline_copies_mutable_entries() -> None:
    entries = [
        FallbackBaselineEntry(
            scenario="login",
            stepId="submit",
            variantProfile="default",
            target="submit-button",
            gap="missing-invoke",
            fallbackDriver="vision",
        )
    ]

    baseline = FallbackBaseline(entries=entries)
    entries.append(
        FallbackBaselineEntry(
            scenario="login",
            stepId="cancel",
            variantProfile="default",
            target="cancel-button",
            gap="missing-name",
            fallbackDriver="uia",
        )
    )

    assert len(baseline.entries) == 1
    assert baseline.entries[0].stepId == "submit"


def test_scenario_flow_definition_copies_mutable_steps() -> None:
    steps = [FlowStepDefinition(stepId="ready", action="wait")]
    flow = ScenarioFlowDefinition(scenario="login", steps=steps)

    steps.append(FlowStepDefinition(stepId="press", action="click", target="submit-button", via="uia"))

    assert tuple(step.stepId for step in flow.steps) == ("ready",)


def test_flow_definition_copies_mutable_steps() -> None:
    steps = [FlowStepDefinition(stepId="ready", action="wait")]
    flow = FlowDefinition(name="submit", steps=steps)

    steps.append(FlowStepDefinition(stepId="press", action="click", target="submit-button", via="uia"))

    assert tuple(step.stepId for step in flow.steps) == ("ready",)


def test_scenario_definition_v1_copies_mutable_steps() -> None:
    steps = [FlowStepDefinition(stepId="ready", action="wait")]
    scenario = ScenarioDefinitionV1(
        apiVersion="client-automation-contracts.v1",
        scenario_id="login",
        metadata={"id": "login"},
        defaults={},
        steps=steps,
        assertions=[],
        policy={},
    )

    steps.append(FlowStepDefinition(stepId="press", action="click", target="submit-button", via="uia"))

    assert tuple(step.stepId for step in scenario.steps) == ("ready",)


def test_waiver_identity_key_includes_variant_scope_and_target() -> None:
    waiver = Waiver(
        scenario="login",
        stepId="submit",
        variantProfile="default",
        scope="coverage-gap",
        target="submit-button",
        gap="missing-invoke",
        owner="qa",
        reason="tracked externally",
        expiry="2026-12-31",
    )

    assert waiver.identity_key() == (
        "login",
        "submit",
        "default",
        "coverage-gap",
        "submit-button",
        "missing-invoke",
    )
    assert waiver.identity_key() != Waiver(
        scenario="login",
        stepId="submit",
        variantProfile="compact",
        scope="coverage-gap",
        target="submit-button",
        gap="missing-invoke",
        owner="qa",
        reason="tracked externally",
        expiry="2026-12-31",
    ).identity_key()
    assert waiver.identity_key() != Waiver(
        scenario="login",
        stepId="submit",
        variantProfile="default",
        scope="coverage-gap",
        target="submit-button-alt",
        gap="missing-invoke",
        owner="qa",
        reason="tracked externally",
        expiry="2026-12-31",
    ).identity_key()
    assert waiver.identity_key() != Waiver(
        scenario="login",
        stepId="submit",
        variantProfile="default",
        scope="coverage-gap",
        target="submit-button",
        gap="missing-name",
        owner="qa",
        reason="tracked externally",
        expiry="2026-12-31",
    ).identity_key()
    assert waiver.identity_key() != Waiver(
        scenario="login",
        stepId="submit",
        variantProfile="default",
        scope="coverage-risk",
        target="submit-button",
        gap="missing-invoke",
        owner="qa",
        reason="tracked externally",
        expiry="2026-12-31",
    ).identity_key()


@pytest.mark.parametrize(
    "kind",
    [
        ArtifactKind.RAW_SCREENSHOT,
        ArtifactKind.OCR_TEXT,
        ArtifactKind.UIA_DUMP,
        ArtifactKind.TEMPLATE_CROP,
    ],
)
def test_restricted_default_for_raw_sensitive_artifact_kinds(kind: ArtifactKind) -> None:
    assert artifact_default_classification(kind) is ArtifactClassification.RESTRICTED


def test_coverage_summary_artifact_defaults_to_safe() -> None:
    assert artifact_default_classification(ArtifactKind.COVERAGE_SUMMARY) is ArtifactClassification.SAFE


def test_artifact_classification_enum_includes_required_classes() -> None:
    assert {classification.value for classification in ArtifactClassification} == {
        "safe",
        "sensitive-local",
        "restricted",
    }


def test_yaml_parsers_load_immutable_models() -> None:
    locator_set = load_locator_set_yaml(_locator_yaml())
    flow_set = load_flow_set_yaml(_flow_yaml())
    scenario = load_scenario_yaml(_scenario_yaml())

    assert isinstance(locator_set, LocatorSet)
    assert isinstance(flow_set, FlowSet)
    assert isinstance(scenario, ScenarioDefinitionV1)
    assert locator_set.locators["submit-button"].uia.target == "submit-button"
    assert locator_set.locators["submit-button"].vision.review_state is ReviewState.REVIEWED
    assert flow_set.flows["submit"].steps[0].action == "wait_visible"
    assert scenario.scenario_id == "login"
    assert scenario.variantProfile == "compact"
    assert scenario.defaults["via"] == "uia"

    with pytest.raises(TypeError):
        locator_set.locators["other"] = object()
    with pytest.raises(TypeError):
        flow_set.flows["submit"].steps[0].params["timeoutMs"] = 100
    with pytest.raises(TypeError):
        scenario.steps[0].params["value"] = "changed"


@pytest.mark.parametrize(
    ("loader", "yaml_text", "message"),
    [
        (load_locator_set_yaml, "[]", "LocatorSet root must be a mapping"),
        (load_locator_set_yaml, "apiVersion: wrong\nkind: LocatorSet\nmetadata: {}\nlocators: {}\n", "Unsupported apiVersion"),
        (load_flow_set_yaml, "apiVersion: client-automation-contracts.v1\nkind: LocatorSet\nmetadata: {}\nflows: {}\n", "Expected kind FlowSet"),
        (load_flow_set_yaml, "apiVersion: [", "Invalid YAML"),
        (load_scenario_yaml, "apiVersion: client-automation-contracts.v1\nkind: Scenario\nmetadata: {}\nsteps: []\nassertions: []\n", "metadata.id is required"),
        (load_scenario_yaml, "apiVersion: client-automation-contracts.v1\nkind: Scenario\nmetadata:\n  id: login\ndefaults: {}\nsteps: []\n", "Missing required section 'assertions'"),
        (load_locator_set_yaml, "apiVersion: client-automation-contracts.v1\nkind: LocatorSet\nmetadata: {}\nlocators:\n  submit:\n    uia:\n      target: ${target}\n", "Unresolved placeholder"),
    ],
)
def test_yaml_parsers_reject_invalid_documents(loader: object, yaml_text: str, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        loader(yaml_text)


def test_dry_run_compile_expands_flow_and_direct_steps_in_deterministic_order() -> None:
    compiled = compile_dry_run(
        scenario=load_scenario_yaml(_scenario_yaml()),
        flow_set=load_flow_set_yaml(_flow_yaml()),
        locator_set=load_locator_set_yaml(_locator_yaml()),
    )

    assert tuple(step.stepId for step in compiled) == ("start", "ready", "press", "read-status")
    assert tuple(step.action for step in compiled) == ("wait", "wait_visible", "click", "read")
    assert compiled[1].target == "submit-button"
    assert compiled[1].via == "uia"
    assert compiled[1].fallbackVia == "vision"
    assert compiled[1].locator.uia.target == "submit-button"


def test_dry_run_compile_rejects_missing_flow_and_missing_target_locator() -> None:
    with pytest.raises(ValueError, match="Missing flow 'missing'"):
        compile_dry_run(
            scenario=load_scenario_yaml(_scenario_yaml(steps="- stepId: use-flow\n  action: run_flow\n  flow: missing\n")),
            flow_set=load_flow_set_yaml(_flow_yaml()),
            locator_set=load_locator_set_yaml(_locator_yaml()),
        )

    with pytest.raises(ValueError, match="Missing target locator 'missing-target'"):
        compile_dry_run(
            scenario=load_scenario_yaml(_scenario_yaml(steps="- stepId: missing\n  action: wait\n  target: missing-target\n")),
            flow_set=load_flow_set_yaml(_flow_yaml()),
            locator_set=load_locator_set_yaml(_locator_yaml()),
        )


def test_dry_run_compile_rejects_click_via_vision_and_click_fallback_via_vision() -> None:
    with pytest.raises(ValueError, match="Driver 'vision' does not support action 'click'"):
        compile_dry_run(
            scenario=load_scenario_yaml(_scenario_yaml(defaults="via: vision", steps="- stepId: press\n  action: click\n  target: submit-button\n")),
            flow_set=load_flow_set_yaml(_flow_yaml()),
            locator_set=load_locator_set_yaml(_locator_yaml()),
        )

    with pytest.raises(ValueError, match="Driver 'vision' does not support action 'click'"):
        compile_dry_run(
            scenario=load_scenario_yaml(_scenario_yaml(defaults="via: uia\nfallbackVia: vision", steps="- stepId: press\n  action: click\n  target: submit-button\n")),
            flow_set=load_flow_set_yaml(_flow_yaml()),
            locator_set=load_locator_set_yaml(_locator_yaml()),
        )


def test_dry_run_compile_allows_reviewed_vision_fallback_for_non_mutating_actions() -> None:
    compiled = compile_dry_run(
        scenario=load_scenario_yaml(_scenario_yaml(steps="- stepId: ready\n  action: assert\n  target: submit-button\n")),
        flow_set=load_flow_set_yaml(_flow_yaml()),
        locator_set=load_locator_set_yaml(_locator_yaml()),
    )

    assert compiled[0].fallbackVia == "vision"


@pytest.mark.parametrize("action", ["wait", "assert", "screenshot"])
def test_dry_run_compile_allows_reviewed_vision_primary_for_non_mutating_actions(action: str) -> None:
    compiled = compile_dry_run(
        scenario=load_scenario_yaml(
            _scenario_yaml(
                defaults="via: uia",
                steps=f"- stepId: vision-step\n  action: {action}\n  target: submit-button\n  via: vision\n",
            )
        ),
        flow_set=load_flow_set_yaml(_flow_yaml()),
        locator_set=load_locator_set_yaml(_locator_yaml()),
    )

    assert compiled[0].via == "vision"


def test_dry_run_compile_rejects_explicit_vision_primary_without_reviewed_lane() -> None:
    with pytest.raises(ValueError, match="Vision primary for target 'submit-button' requires reviewed or ci-approved locator lane"):
        compile_dry_run(
            scenario=load_scenario_yaml(
                _scenario_yaml(
                    defaults="via: uia",
                    steps="- stepId: ready\n  action: wait\n  target: submit-button\n  via: vision\n",
                )
            ),
            flow_set=load_flow_set_yaml(_flow_yaml()),
            locator_set=load_locator_set_yaml(_locator_yaml(vision_review_state="generated")),
        )


def test_dry_run_compile_rejects_default_vision_primary_without_reviewed_lane() -> None:
    with pytest.raises(ValueError, match="Vision primary for target 'submit-button' requires reviewed or ci-approved locator lane"):
        compile_dry_run(
            scenario=load_scenario_yaml(
                _scenario_yaml(
                    defaults="via: vision",
                    steps="- stepId: ready\n  action: wait\n  target: submit-button\n",
                )
            ),
            flow_set=load_flow_set_yaml(_flow_yaml()),
            locator_set=load_locator_set_yaml(_locator_yaml(vision_review_state="generated")),
        )


def test_dry_run_compile_rejects_vision_primary_when_locator_has_no_vision_lane() -> None:
    with pytest.raises(ValueError, match="Vision primary for target 'submit-button' requires reviewed or ci-approved locator lane"):
        compile_dry_run(
            scenario=load_scenario_yaml(
                _scenario_yaml(
                    defaults="via: vision",
                    steps="- stepId: ready\n  action: wait\n  target: submit-button\n",
                )
            ),
            flow_set=load_flow_set_yaml(_flow_yaml()),
            locator_set=load_locator_set_yaml(_locator_yaml_without_vision()),
        )


def test_dry_run_compile_rejects_unreviewed_vision_fallback() -> None:
    with pytest.raises(ValueError, match="Vision fallback for target 'submit-button' requires reviewed or ci-approved locator lane"):
        compile_dry_run(
            scenario=load_scenario_yaml(_scenario_yaml(steps="- stepId: ready\n  action: wait\n  target: submit-button\n")),
            flow_set=load_flow_set_yaml(_flow_yaml()),
            locator_set=load_locator_set_yaml(_locator_yaml(vision_review_state="generated")),
        )


def test_dry_run_compile_allows_reviewed_pointer_fallback_for_mutating_actions() -> None:
    compiled = compile_dry_run(
        scenario=load_scenario_yaml(_scenario_yaml(steps="- stepId: press\n  action: click\n  target: submit-button\n  fallbackVia: pointer\n")),
        flow_set=load_flow_set_yaml(_flow_yaml()),
        locator_set=load_locator_set_yaml(_locator_yaml(include_pointer=True)),
    )

    assert compiled[0].fallbackVia == "pointer"


def test_dry_run_compile_rejects_pointer_fallback_without_reviewed_vision_lane() -> None:
    with pytest.raises(ValueError, match="requires reviewed vision lane"):
        compile_dry_run(
            scenario=load_scenario_yaml(_scenario_yaml(steps="- stepId: press\n  action: click\n  target: submit-button\n  fallbackVia: pointer\n")),
            flow_set=load_flow_set_yaml(_flow_yaml()),
            locator_set=load_locator_set_yaml(_locator_yaml(vision_review_state="generated", include_pointer=True)),
        )


def test_dry_run_compile_rejects_pointer_fallback_without_reviewed_pointer_lane() -> None:
    with pytest.raises(ValueError, match="requires reviewed pointer lane"):
        compile_dry_run(
            scenario=load_scenario_yaml(_scenario_yaml(steps="- stepId: press\n  action: click\n  target: submit-button\n  fallbackVia: pointer\n")),
            flow_set=load_flow_set_yaml(_flow_yaml()),
            locator_set=load_locator_set_yaml(_locator_yaml(include_pointer=True, pointer_review_state="generated")),
        )


def test_source_hashing_is_deterministic_and_content_sensitive() -> None:
    first = compute_source_hashes({"scenario.yaml": "a", "flows.yaml": "b"})
    second = compute_source_hashes({"flows.yaml": "b", "scenario.yaml": "a"})
    changed = compute_source_hashes({"scenario.yaml": "a", "flows.yaml": "changed"})

    assert first == second
    assert first["scenario.yaml"].startswith("sha256:")
    assert first != changed


def _coverage_snapshot() -> CoverageSnapshot:
    return CoverageSnapshot(
        apiVersion="client-automation-contracts.v1",
        snapshotId="snapshot-1",
        windowBindingId="binding-1",
        windowBinding=_window_binding(),
        sourceHashes={"map.yaml": "sha256:a"},
        discoveryFingerprint="discovery-a",
        createdAt="2026-01-01T00:00:00Z",
        entries=[],
        variantProfile="default",
    )


def _window_binding(
    *,
    processId: int = 100,
    windowHandle: str = "0xabc",
    windowTitle: str = "Window",
    rootAutomationFingerprint: str = "root-a",
    bounds: Bounds = Bounds(0, 0, 800, 600),
    capturedAt: str = "2026-01-01T00:00:00Z",
) -> WindowBinding:
    return WindowBinding(
        apiVersion="client-automation-contracts.v1",
        bindingId="binding-1",
        processId=processId,
        windowHandle=windowHandle,
        windowTitle=windowTitle,
        rootAutomationFingerprint=rootAutomationFingerprint,
        bounds=bounds,
        capturedAt=capturedAt,
    )


def _locator_yaml(
    *,
    vision_review_state: str = "reviewed",
    include_pointer: bool = False,
    pointer_review_state: str = "reviewed",
) -> str:
    pointer_lane = (
        f"""
    pointer:
      target: submit-button
      selectors:
        point: center
      reviewState: {pointer_review_state}
"""
        if include_pointer
        else ""
    )
    return f"""
apiVersion: client-automation-contracts.v1
kind: LocatorSet
metadata:
  id: locators
locators:
  submit-button:
    uia:
      target: submit-button
      selectors:
        automationId: submit
      reviewState: reviewed
    vision:
      target: submit-button
      selectors:
        text: Submit
      reviewState: {vision_review_state}
{pointer_lane}
"""


def _locator_yaml_without_vision() -> str:
    return """
apiVersion: client-automation-contracts.v1
kind: LocatorSet
metadata:
  id: locators
locators:
  submit-button:
    uia:
      target: submit-button
      selectors:
        automationId: submit
      reviewState: reviewed
"""


def _flow_yaml() -> str:
    return """
apiVersion: client-automation-contracts.v1
kind: FlowSet
metadata:
  id: flows
flows:
  submit:
    reviewState: reviewed
    steps:
      - stepId: ready
        action: wait_visible
        target: submit-button
        params:
          timeoutMs: 500
      - stepId: press
        action: click
        target: submit-button
        fallbackVia: null
"""


def _scenario_yaml(
    *,
    defaults: str = "via: uia\nfallbackVia: vision",
    steps: str = "- stepId: start\n  action: wait\n  fallbackVia: null\n- stepId: submit-flow\n  action: run_flow\n  flow: submit\n- stepId: read-status\n  action: read\n  target: submit-button\n  fallbackVia: null",
) -> str:
    return f"""
apiVersion: client-automation-contracts.v1
kind: Scenario
metadata:
  id: login
defaults:
  variantProfile: compact
{_indent(defaults, 2)}
steps:
{_indent(steps, 2)}
assertions: []
policy:
  maxRetries: 1
"""


def _indent(text: str, spaces: int) -> str:
    prefix = " " * spaces
    return "\n".join(f"{prefix}{line}" if line else line for line in text.splitlines())


