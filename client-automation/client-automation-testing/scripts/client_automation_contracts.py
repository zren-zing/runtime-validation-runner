from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from enum import Enum
from types import MappingProxyType
from typing import Any, Mapping

import yaml


API_VERSION = "client-automation-contracts.v1"

UIA_DRIVER = "uia"
VISION_DRIVER = "vision"
POINTER_DRIVER = "pointer"

MUTATING_ACTIONS = frozenset({"click", "fill", "invoke", "drag", "type", "right_click", "double_click"})
POINTER_ACTIONS = frozenset({"click", "fill", "drag", "type", "right_click", "double_click"})
NON_MUTATING_ACTIONS = frozenset({"wait", "assert", "read", "screenshot"})
VISUAL_PROOF_ACTIONS = frozenset({"wait", "assert", "screenshot"})
SUPPORTED_STEP_ACTIONS = frozenset(
    {
        "wait",
        "assert",
        "read",
        "screenshot",
        "click",
        "fill",
        "invoke",
        "drag",
        "type",
        "right_click",
        "double_click",
        "wait_visible",
        "run_flow",
    }
)

DRIVER_CAPABILITIES: Mapping[str, frozenset[str]] = {
    UIA_DRIVER: MUTATING_ACTIONS | NON_MUTATING_ACTIONS,
    VISION_DRIVER: VISUAL_PROOF_ACTIONS,
    POINTER_DRIVER: POINTER_ACTIONS,
}


class ReviewState(str, Enum):
    GENERATED = "generated"
    VALIDATED = "validated"
    REVIEWED = "reviewed"
    CI_APPROVED = "ci-approved"


class ArtifactClassification(str, Enum):
    SAFE = "safe"
    SENSITIVE_LOCAL = "sensitive-local"
    RESTRICTED = "restricted"


class ArtifactKind(str, Enum):
    RAW_SCREENSHOT = "raw-screenshot"
    OCR_TEXT = "ocr-text"
    UIA_DUMP = "uia-dump"
    TEMPLATE_CROP = "template-crop"
    COVERAGE_SUMMARY = "coverage-summary"


@dataclass(frozen=True, slots=True)
class Bounds:
    x: int
    y: int
    width: int
    height: int


@dataclass(frozen=True, slots=True)
class WindowBinding:
    apiVersion: str
    bindingId: str
    processId: int
    windowHandle: str
    windowTitle: str
    rootAutomationFingerprint: str
    bounds: Bounds
    capturedAt: str

    def identity_key(self) -> tuple[str, str, int, str, str, str, tuple[int, int, int, int], str]:
        return (
            self.apiVersion,
            self.bindingId,
            self.processId,
            self.windowHandle,
            self.windowTitle,
            self.rootAutomationFingerprint,
            (self.bounds.x, self.bounds.y, self.bounds.width, self.bounds.height),
            self.capturedAt,
        )


@dataclass(frozen=True, slots=True)
class LocatorLaneReview:
    uia: ReviewState | None = None
    vision: ReviewState | None = None
    pointer: ReviewState | None = None

    def is_uia_reviewed(self) -> bool:
        return _is_reviewed(self.uia)

    def is_vision_reviewed(self) -> bool:
        return _is_reviewed(self.vision)

    def is_pointer_reviewed(self) -> bool:
        return _is_reviewed(self.pointer)


@dataclass(frozen=True, slots=True)
class LocatorReviewState:
    uia: ReviewState = ReviewState.GENERATED
    vision: ReviewState = ReviewState.GENERATED
    pointer: ReviewState = ReviewState.GENERATED


@dataclass(frozen=True, slots=True)
class FlowReviewState:
    state: ReviewState = ReviewState.GENERATED

    def is_reviewed(self) -> bool:
        return _is_reviewed(self.state)


@dataclass(frozen=True, slots=True)
class CoverageSnapshot:
    apiVersion: str
    snapshotId: str
    windowBindingId: str
    windowBinding: WindowBinding
    sourceHashes: Mapping[str, str]
    discoveryFingerprint: str
    createdAt: str
    entries: tuple[object, ...] | list[object] = field(default_factory=tuple)
    variantProfile: str = "default"

    def __post_init__(self) -> None:
        object.__setattr__(self, "sourceHashes", _immutable_mapping(self.sourceHashes))
        object.__setattr__(self, "entries", _freeze_sequence(self.entries))

    def is_fresh_for(
        self,
        *,
        apiVersion: str,
        windowBindingId: str,
        windowBinding: WindowBinding,
        sourceHashes: Mapping[str, str],
        discoveryFingerprint: str,
        variantProfile: str,
    ) -> bool:
        return (
            self.apiVersion == apiVersion
            and self.windowBindingId == windowBindingId
            and self.windowBinding.identity_key() == windowBinding.identity_key()
            and dict(self.sourceHashes) == dict(sourceHashes)
            and self.discoveryFingerprint == discoveryFingerprint
            and self.variantProfile == variantProfile
        )

    def validate_fresh_for(
        self,
        *,
        apiVersion: str,
        windowBindingId: str,
        windowBinding: WindowBinding,
        sourceHashes: Mapping[str, str],
        discoveryFingerprint: str,
        variantProfile: str,
    ) -> None:
        if not self.is_fresh_for(
            apiVersion=apiVersion,
            windowBindingId=windowBindingId,
            windowBinding=windowBinding,
            sourceHashes=sourceHashes,
            discoveryFingerprint=discoveryFingerprint,
            variantProfile=variantProfile,
        ):
            raise ValueError("Coverage snapshot is stale for the requested inputs")


@dataclass(frozen=True, slots=True)
class FallbackBaselineEntry:
    scenario: str
    stepId: str
    variantProfile: str
    target: str
    gap: str
    fallbackDriver: str

    def identity_key(self) -> tuple[str, str, str, str, str, str]:
        return (
            self.scenario,
            self.stepId,
            self.variantProfile,
            self.target,
            self.gap,
            self.fallbackDriver,
        )


@dataclass(frozen=True, slots=True)
class FallbackBaseline:
    entries: tuple[FallbackBaselineEntry, ...] = field(default_factory=tuple)

    def __post_init__(self) -> None:
        object.__setattr__(self, "entries", tuple(self.entries))

    def identity_keys(self) -> tuple[tuple[str, str, str, str, str, str], ...]:
        return tuple(entry.identity_key() for entry in self.entries)


@dataclass(frozen=True, slots=True)
class Waiver:
    scenario: str
    stepId: str
    variantProfile: str
    scope: str
    target: str
    gap: str
    owner: str
    reason: str
    expiry: str

    def identity_key(self) -> tuple[str, str, str, str, str, str]:
        return (
            self.scenario,
            self.stepId,
            self.variantProfile,
            self.scope,
            self.target,
            self.gap,
        )


@dataclass(frozen=True, slots=True)
class LocatorLaneDefinition:
    lane: str
    driver: str
    target: str
    selectors: Mapping[str, str] = field(default_factory=dict)
    review_state: ReviewState = ReviewState.GENERATED

    def __post_init__(self) -> None:
        validate_driver_name(self.driver)
        object.__setattr__(self, "selectors", _immutable_mapping(self.selectors))


@dataclass(frozen=True, slots=True)
class FlowStepDefinition:
    stepId: str
    action: str
    target: str | None = None
    via: str | None = None
    fallbackVia: str | None = None
    flow: str | None = None
    params: Mapping[str, object] = field(default_factory=dict)
    via_is_explicit: bool = field(default=False, repr=False, compare=False)
    fallback_via_is_explicit: bool = field(default=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        if self.via == POINTER_DRIVER:
            raise ValueError("Driver 'pointer' is fallback-only; use fallbackVia")
        if self.via is not None:
            validate_driver_action(self.via, self.action)
        if self.fallbackVia is not None:
            validate_driver_action(self.fallbackVia, self.action)
        object.__setattr__(self, "params", _immutable_mapping(self.params))


@dataclass(frozen=True, slots=True)
class ScenarioFlowDefinition:
    scenario: str
    variantProfile: str = "default"
    steps: tuple[FlowStepDefinition, ...] = field(default_factory=tuple)
    review_state: ReviewState = ReviewState.GENERATED

    def __post_init__(self) -> None:
        object.__setattr__(self, "steps", tuple(self.steps))


@dataclass(frozen=True, slots=True)
class LocatorDefinition:
    target: str
    uia: LocatorLaneDefinition | None = None
    vision: LocatorLaneDefinition | None = None
    pointer: LocatorLaneDefinition | None = None


@dataclass(frozen=True, slots=True)
class LocatorSet:
    apiVersion: str
    metadata: Mapping[str, object]
    locators: Mapping[str, LocatorDefinition]

    def __post_init__(self) -> None:
        object.__setattr__(self, "metadata", _immutable_mapping(self.metadata))
        object.__setattr__(self, "locators", _immutable_mapping(self.locators))


@dataclass(frozen=True, slots=True)
class FlowDefinition:
    name: str
    steps: tuple[FlowStepDefinition, ...]
    review_state: ReviewState = ReviewState.GENERATED

    def __post_init__(self) -> None:
        object.__setattr__(self, "steps", tuple(self.steps))


@dataclass(frozen=True, slots=True)
class FlowSet:
    apiVersion: str
    metadata: Mapping[str, object]
    flows: Mapping[str, FlowDefinition]

    def __post_init__(self) -> None:
        object.__setattr__(self, "metadata", _immutable_mapping(self.metadata))
        object.__setattr__(self, "flows", _immutable_mapping(self.flows))


@dataclass(frozen=True, slots=True)
class ScenarioDefinitionV1:
    apiVersion: str
    scenario_id: str
    metadata: Mapping[str, object]
    defaults: Mapping[str, object]
    steps: tuple[FlowStepDefinition, ...]
    assertions: tuple[object, ...]
    policy: Mapping[str, object]
    variantProfile: str = "default"

    def __post_init__(self) -> None:
        object.__setattr__(self, "metadata", _immutable_mapping(self.metadata))
        object.__setattr__(self, "defaults", _immutable_mapping(self.defaults))
        object.__setattr__(self, "steps", tuple(self.steps))
        object.__setattr__(self, "assertions", _freeze_sequence(self.assertions))
        object.__setattr__(self, "policy", _immutable_mapping(self.policy))


@dataclass(frozen=True, slots=True)
class CompiledStep:
    stepId: str
    action: str
    target: str | None
    via: str | None
    fallbackVia: str | None
    params: Mapping[str, object]
    locator: LocatorDefinition | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "params", _immutable_mapping(self.params))


def declared_driver_names() -> tuple[str, str, str]:
    return (UIA_DRIVER, VISION_DRIVER, POINTER_DRIVER)


def driver_supports_action(driver: str, action: str) -> bool:
    capabilities = DRIVER_CAPABILITIES.get(driver)
    return capabilities is not None and action in capabilities


def validate_driver_name(driver: str) -> str:
    if driver not in DRIVER_CAPABILITIES:
        expected = ", ".join(declared_driver_names())
        raise ValueError(f"Unknown driver '{driver}'. Expected one of: {expected}")
    return driver


def validate_driver_action(driver: str, action: str) -> str:
    validate_driver_name(driver)
    validation_action = _action_for_driver_validation(action)
    if not driver_supports_action(driver, validation_action):
        raise ValueError(f"Driver '{driver}' does not support action '{action}'")
    return action


def load_locator_set_yaml(text: str) -> LocatorSet:
    root = _load_contract_yaml(text, "LocatorSet")
    locators = _required_mapping(root, "locators", "LocatorSet")
    parsed = {
        key: _parse_locator_definition(str(key), value)
        for key, value in locators.items()
    }
    return LocatorSet(
        apiVersion=str(root["apiVersion"]),
        metadata=_required_mapping(root, "metadata", "LocatorSet"),
        locators=parsed,
    )


def load_flow_set_yaml(text: str) -> FlowSet:
    root = _load_contract_yaml(text, "FlowSet")
    flows = _required_mapping(root, "flows", "FlowSet")
    parsed = {
        str(name): _parse_flow_definition(str(name), value)
        for name, value in flows.items()
    }
    return FlowSet(
        apiVersion=str(root["apiVersion"]),
        metadata=_required_mapping(root, "metadata", "FlowSet"),
        flows=parsed,
    )


def load_scenario_yaml(text: str) -> ScenarioDefinitionV1:
    root = _load_contract_yaml(text, "Scenario")
    metadata = _required_mapping(root, "metadata", "Scenario")
    scenario_id = metadata.get("id")
    if not isinstance(scenario_id, str) or not scenario_id:
        raise ValueError("Scenario metadata.id is required")
    defaults = _required_mapping(root, "defaults", "Scenario")
    steps = _required_sequence(root, "steps", "Scenario")
    assertions = _required_sequence(root, "assertions", "Scenario")
    policy = root.get("policy", {})
    if not isinstance(policy, Mapping):
        raise ValueError("Scenario section 'policy' must be a mapping")
    variant_profile = defaults.get("variantProfile", "default")
    if not isinstance(variant_profile, str):
        raise ValueError("Scenario defaults.variantProfile must be a string")
    return ScenarioDefinitionV1(
        apiVersion=str(root["apiVersion"]),
        scenario_id=scenario_id,
        metadata=metadata,
        defaults=defaults,
        steps=tuple(_parse_step_definition(step) for step in steps),
        assertions=tuple(assertions),
        policy=policy,
        variantProfile=variant_profile,
    )


def compile_dry_run(
    *,
    scenario: ScenarioDefinitionV1,
    flow_set: FlowSet,
    locator_set: LocatorSet,
) -> tuple[CompiledStep, ...]:
    compiled: list[CompiledStep] = []
    for step in scenario.steps:
        if step.action == "run_flow":
            if not step.flow:
                raise ValueError(f"Step '{step.stepId}' is missing flow")
            flow = flow_set.flows.get(step.flow)
            if flow is None:
                raise ValueError(f"Missing flow '{step.flow}'")
            for flow_step in flow.steps:
                compiled.append(_compile_step(flow_step, scenario.defaults, locator_set))
        else:
            compiled.append(_compile_step(step, scenario.defaults, locator_set))
    return tuple(compiled)


def compute_source_hashes(sources: Mapping[str, str]) -> Mapping[str, str]:
    return MappingProxyType(
        {
            path: f"sha256:{hashlib.sha256(text.encode('utf-8')).hexdigest()}"
            for path, text in sorted(sources.items())
        }
    )


def artifact_default_classification(kind: ArtifactKind | str) -> ArtifactClassification:
    normalized = ArtifactKind(kind)
    if normalized in {
        ArtifactKind.RAW_SCREENSHOT,
        ArtifactKind.OCR_TEXT,
        ArtifactKind.UIA_DUMP,
        ArtifactKind.TEMPLATE_CROP,
    }:
        return ArtifactClassification.RESTRICTED
    return ArtifactClassification.SAFE


def _is_reviewed(state: ReviewState | None) -> bool:
    return state in {ReviewState.REVIEWED, ReviewState.CI_APPROVED}


def _action_for_driver_validation(action: str) -> str:
    return "wait" if action == "wait_visible" else action


def _load_contract_yaml(text: str, expected_kind: str) -> Mapping[str, object]:
    try:
        loaded = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise ValueError("Invalid YAML") from exc
    if not isinstance(loaded, Mapping):
        raise ValueError(f"{expected_kind} root must be a mapping")
    _reject_unresolved_placeholders(loaded)
    if loaded.get("apiVersion") != API_VERSION:
        raise ValueError(f"Unsupported apiVersion '{loaded.get('apiVersion')}'")
    if loaded.get("kind") != expected_kind:
        raise ValueError(f"Expected kind {expected_kind}")
    _required_mapping(loaded, "metadata", expected_kind)
    return loaded


def _reject_unresolved_placeholders(value: object) -> None:
    if isinstance(value, str) and re.search(r"\$\{[^}]+\}", value):
        raise ValueError(f"Unresolved placeholder '{value}'")
    if isinstance(value, Mapping):
        for nested in value.values():
            _reject_unresolved_placeholders(nested)
    elif isinstance(value, (list, tuple)):
        for nested in value:
            _reject_unresolved_placeholders(nested)


def _required_mapping(root: Mapping[str, object], section: str, kind: str) -> Mapping[str, object]:
    value = root.get(section)
    if value is None:
        raise ValueError(f"Missing required section '{section}' in {kind}")
    if not isinstance(value, Mapping):
        raise ValueError(f"{kind} section '{section}' must be a mapping")
    return value


def _required_sequence(root: Mapping[str, object], section: str, kind: str) -> list[object]:
    value = root.get(section)
    if value is None:
        raise ValueError(f"Missing required section '{section}' in {kind}")
    if not isinstance(value, list):
        raise ValueError(f"{kind} section '{section}' must be a sequence")
    return value


def _parse_locator_definition(target_key: str, value: object) -> LocatorDefinition:
    if not isinstance(value, Mapping):
        raise ValueError(f"Locator '{target_key}' must be a mapping")
    uia = _parse_locator_lane(target_key, "uia", value.get("uia"))
    vision = _parse_locator_lane(target_key, "vision", value.get("vision"))
    pointer = _parse_locator_lane(target_key, "pointer", value.get("pointer"))
    if uia is None and vision is None and pointer is None:
        raise ValueError(f"Locator '{target_key}' must define uia, vision, or pointer lane")
    return LocatorDefinition(target=target_key, uia=uia, vision=vision, pointer=pointer)


def _parse_locator_lane(target_key: str, driver: str, value: object) -> LocatorLaneDefinition | None:
    if value is None:
        return None
    if not isinstance(value, Mapping):
        raise ValueError(f"Locator '{target_key}' lane '{driver}' must be a mapping")
    lane_target = value.get("target", target_key)
    if not isinstance(lane_target, str):
        raise ValueError(f"Locator '{target_key}' lane '{driver}' target must be a string")
    selectors = value.get("selectors", {})
    if not isinstance(selectors, Mapping):
        raise ValueError(f"Locator '{target_key}' lane '{driver}' selectors must be a mapping")
    return LocatorLaneDefinition(
        lane=driver,
        driver=driver,
        target=lane_target,
        selectors=selectors,
        review_state=_parse_review_state(value.get("reviewState", ReviewState.GENERATED.value)),
    )


def _parse_flow_definition(name: str, value: object) -> FlowDefinition:
    if not isinstance(value, Mapping):
        raise ValueError(f"Flow '{name}' must be a mapping")
    steps = value.get("steps")
    if not isinstance(steps, list):
        raise ValueError(f"Flow '{name}' steps must be a sequence")
    return FlowDefinition(
        name=name,
        steps=tuple(_parse_step_definition(step) for step in steps),
        review_state=_parse_review_state(value.get("reviewState", ReviewState.GENERATED.value)),
    )


def _parse_step_definition(value: object) -> FlowStepDefinition:
    if not isinstance(value, Mapping):
        raise ValueError("Step must be a mapping")
    step_id = value.get("stepId")
    action = value.get("action")
    if not isinstance(step_id, str) or not step_id:
        raise ValueError("Step stepId is required")
    if not isinstance(action, str) or action not in SUPPORTED_STEP_ACTIONS:
        raise ValueError(f"Step '{step_id}' has unsupported action '{action}'")
    params = value.get("params", {})
    if not isinstance(params, Mapping):
        raise ValueError(f"Step '{step_id}' params must be a mapping")
    return FlowStepDefinition(
        stepId=step_id,
        action=action,
        target=_optional_string(value, "target", step_id),
        via=_optional_string(value, "via", step_id),
        fallbackVia=_optional_string(value, "fallbackVia", step_id),
        flow=_optional_string(value, "flow", step_id),
        params=params,
        via_is_explicit="via" in value,
        fallback_via_is_explicit="fallbackVia" in value,
    )


def _optional_string(value: Mapping[str, object], key: str, step_id: str) -> str | None:
    item = value.get(key)
    if item is None:
        return None
    if not isinstance(item, str):
        raise ValueError(f"Step '{step_id}' {key} must be a string")
    return item


def _parse_review_state(value: object) -> ReviewState:
    try:
        return ReviewState(value)
    except ValueError as exc:
        raise ValueError(f"Unknown review state '{value}'") from exc


def _compile_step(
    step: FlowStepDefinition,
    defaults: Mapping[str, object],
    locator_set: LocatorSet,
) -> CompiledStep:
    locator = None
    if step.target is not None:
        locator = locator_set.locators.get(step.target)
        if locator is None:
            raise ValueError(f"Missing target locator '{step.target}'")
    via = step.via if step.via_is_explicit else _default_driver(defaults, "via")
    fallback_via = step.fallbackVia if step.fallback_via_is_explicit else _default_driver(defaults, "fallbackVia")
    if via is not None:
        if via == POINTER_DRIVER:
            raise ValueError(f"Step '{step.stepId}' primary lane 'pointer' is not supported; use fallbackVia")
        validate_driver_action(via, step.action)
        _validate_vision_driver(step, via, locator, "primary")
        _validate_pointer_driver(step, via, locator, "primary")
    if fallback_via is not None:
        validate_driver_action(fallback_via, step.action)
        _validate_vision_driver(step, fallback_via, locator, "fallback")
        _validate_pointer_driver(step, fallback_via, locator, "fallback")
    return CompiledStep(
        stepId=step.stepId,
        action=step.action,
        target=step.target,
        via=via,
        fallbackVia=fallback_via,
        params=step.params,
        locator=locator,
    )


def _default_driver(defaults: Mapping[str, object], key: str) -> str | None:
    value = defaults.get(key)
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError(f"Scenario defaults.{key} must be a string")
    return value


def _validate_vision_driver(
    step: FlowStepDefinition,
    driver: str,
    locator: LocatorDefinition | None,
    role: str,
) -> None:
    if driver != VISION_DRIVER:
        return
    if locator is None:
        raise ValueError(f"Vision {role} for step '{step.stepId}' requires a target locator")
    if locator.vision is None or not _is_reviewed(locator.vision.review_state):
        raise ValueError(
            f"Vision {role} for target '{step.target}' requires reviewed or ci-approved locator lane"
        )


def _validate_pointer_driver(
    step: FlowStepDefinition,
    driver: str,
    locator: LocatorDefinition | None,
    role: str,
) -> None:
    if driver != POINTER_DRIVER:
        return
    if locator is None:
        raise ValueError(f"Pointer {role} for step '{step.stepId}' requires a target locator")
    if locator.vision is None or not _is_reviewed(locator.vision.review_state):
        raise ValueError(f"Pointer {role} for target '{step.target}' requires reviewed vision lane")
    if locator.pointer is None or not _is_reviewed(locator.pointer.review_state):
        raise ValueError(f"Pointer {role} for target '{step.target}' requires reviewed pointer lane")


def _immutable_mapping(values: Mapping[str, object]) -> Mapping[str, object]:
    return MappingProxyType({key: _freeze_value(value) for key, value in values.items()})


def _freeze_sequence(values: tuple[object, ...] | list[object] | set[object]) -> tuple[object, ...]:
    return tuple(_freeze_value(value) for value in values)


def _freeze_value(value: object) -> object:
    if isinstance(value, Mapping):
        return _immutable_mapping(value)
    if isinstance(value, set):
        try:
            return tuple(_freeze_value(item) for item in sorted(value))
        except TypeError:
            return tuple(_freeze_value(item) for item in value)
    if isinstance(value, (list, tuple)):
        return _freeze_sequence(value)
    return value
