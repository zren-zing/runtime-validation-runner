from __future__ import annotations

from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Callable, Iterable, Mapping

from scripts.client_automation_contracts import (
    FlowSet,
    LocatorDefinition,
    LocatorLaneDefinition,
    LocatorSet,
    POINTER_DRIVER,
    ReviewState,
    ScenarioDefinitionV1,
    VISION_DRIVER,
    compile_dry_run,
    load_flow_set_yaml,
    load_locator_set_yaml,
    load_scenario_yaml,
)
from scripts.client_automation_coverage import CoverageEntry, evaluate_coverage
from scripts.mapper.io.files import LoadedSource, read_required, selected_scenarios


ErrorFactory = Callable[[str, str], dict[str, str]]
REVIEWED_STATES = frozenset({ReviewState.REVIEWED, ReviewState.CI_APPROVED})


@dataclass(frozen=True, slots=True)
class CompiledScenario:
    source: LoadedSource
    scenario: ScenarioDefinitionV1
    steps: tuple[object, ...]


def load_and_compile_selected(
    root: Path,
    scenario: str | None,
    all_scenarios: bool,
    *,
    error_factory: ErrorFactory,
) -> dict[str, object]:
    result = load_contracts_and_scenarios(root, scenario, all_scenarios, error_factory=error_factory)
    errors = list(result["errors"])
    flow_set = result["flow_set"]
    locator_set = result["locator_set"]
    compiled: list[CompiledScenario] = []
    if errors or flow_set is None or locator_set is None:
        return {"compiled": compiled, "errors": errors}

    for source, loaded_scenario in result["scenarios"]:
        try:
            steps = compile_dry_run(
                scenario=loaded_scenario,
                flow_set=flow_set,
                locator_set=locator_set,
            )
            compiled.append(CompiledScenario(source=source, scenario=loaded_scenario, steps=steps))
        except ValueError as exc:
            errors.append(error_factory(source.relative_path, str(exc)))
    return {"compiled": compiled, "errors": errors}


def load_contracts_and_scenarios(
    root: Path,
    scenario: str | None,
    all_scenarios: bool,
    *,
    error_factory: ErrorFactory,
) -> dict[str, object]:
    if not root.is_dir():
        return contract_result(errors=[error_factory(str(root), "automation root is missing or not a directory")])

    locator_source, locator_error = read_required(root, "locators.yaml", error_factory=error_factory)
    flow_source, flow_error = read_required(root, "flows.yaml", error_factory=error_factory)
    scenario_sources, scenario_errors = selected_scenarios(root, scenario, all_scenarios, error_factory=error_factory)
    errors = [error for error in (locator_error, flow_error) if error is not None]
    errors.extend(scenario_errors)
    if errors or locator_source is None or flow_source is None:
        return contract_result(errors=errors)

    locator_set = None
    flow_set = None
    try:
        locator_set = load_locator_set_yaml(locator_source.text)
    except ValueError as exc:
        errors.append(error_factory(locator_source.relative_path, str(exc)))
    try:
        flow_set = load_flow_set_yaml(flow_source.text)
    except ValueError as exc:
        errors.append(error_factory(flow_source.relative_path, str(exc)))

    scenarios: list[tuple[LoadedSource, ScenarioDefinitionV1]] = []
    for source in scenario_sources:
        try:
            scenarios.append((source, load_scenario_yaml(source.text)))
        except ValueError as exc:
            errors.append(error_factory(source.relative_path, str(exc)))
    return contract_result(locator_set=locator_set, flow_set=flow_set, scenarios=scenarios, errors=errors)


def load_locator_set(root: Path, *, error_factory: ErrorFactory) -> tuple[LocatorSet | None, list[dict[str, str]]]:
    if not root.is_dir():
        return None, [error_factory(str(root), "automation root is missing or not a directory")]
    locator_source, locator_error = read_required(root, "locators.yaml", error_factory=error_factory)
    if locator_error is not None or locator_source is None:
        return None, [locator_error] if locator_error is not None else []
    try:
        return load_locator_set_yaml(locator_source.text), []
    except ValueError as exc:
        return None, [error_factory(locator_source.relative_path, str(exc))]


def contract_result(
    *,
    locator_set: LocatorSet | None = None,
    flow_set: FlowSet | None = None,
    scenarios: list[tuple[LoadedSource, ScenarioDefinitionV1]] | None = None,
    errors: list[dict[str, str]] | None = None,
) -> dict[str, object]:
    return {
        "locator_set": locator_set,
        "flow_set": flow_set,
        "scenarios": scenarios or [],
        "errors": errors or [],
    }


def ci_review_errors(compiled: list[CompiledScenario], *, error_factory: ErrorFactory) -> list[dict[str, str]]:
    errors: list[dict[str, str]] = []
    for item in compiled:
        for step in item.steps:
            if step.locator is None:
                continue
            lane = lane_for_driver(step.locator, step.via)
            if lane is not None and lane.review_state not in REVIEWED_STATES:
                errors.append(
                    error_factory(
                        item.source.relative_path,
                        f"Step '{step.stepId}' primary lane '{step.via}' for target '{step.target}' is not reviewed",
                    )
                )
            fallback = lane_for_driver(step.locator, step.fallbackVia)
            if step.fallbackVia == VISION_DRIVER and (fallback is None or fallback.review_state not in REVIEWED_STATES):
                errors.append(
                    error_factory(
                        item.source.relative_path,
                        f"Step '{step.stepId}' vision fallback for target '{step.target}' is not reviewed",
                    )
                )
            if step.fallbackVia == POINTER_DRIVER:
                errors.extend(
                    pointer_fallback_readiness_errors(
                        item.source.relative_path,
                        step.stepId,
                        step.target,
                        step.locator,
                        error_factory=error_factory,
                    )
                )
    return errors


def ci_fallback_errors(
    scenarios: list[tuple[LoadedSource, ScenarioDefinitionV1]],
    flow_set: FlowSet | None,
    locator_set: LocatorSet | None,
    *,
    error_factory: ErrorFactory,
) -> list[dict[str, str]]:
    if flow_set is None or locator_set is None:
        return []
    errors: list[dict[str, str]] = []
    for source, scenario in scenarios:
        for step in expanded_steps(scenario, flow_set):
            fallback = step.fallbackVia if step.fallback_via_is_explicit else default_driver(scenario, "fallbackVia")
            if fallback not in {VISION_DRIVER, POINTER_DRIVER} or step.target is None:
                continue
            locator = locator_set.locators.get(step.target)
            if fallback == VISION_DRIVER:
                lane = locator.vision if locator is not None else None
                if lane is None or lane.review_state not in REVIEWED_STATES:
                    errors.append(
                        error_factory(
                            source.relative_path,
                            f"Step '{step.stepId}' vision fallback for target '{step.target}' is not reviewed",
                        )
                    )
                continue
            errors.extend(
                pointer_fallback_readiness_errors(
                    source.relative_path,
                    step.stepId,
                    step.target,
                    locator,
                    error_factory=error_factory,
                )
            )
    return errors


def pointer_fallback_readiness_errors(
    path: str,
    step_id: str,
    target: str | None,
    locator: LocatorDefinition | None,
    *,
    error_factory: ErrorFactory,
) -> list[dict[str, str]]:
    errors: list[dict[str, str]] = []
    vision_lane = locator.vision if locator is not None else None
    pointer_lane = locator.pointer if locator is not None else None
    if vision_lane is None or vision_lane.review_state not in REVIEWED_STATES:
        errors.append(
            error_factory(
                path,
                f"Step '{step_id}' pointer fallback for target '{target}' requires reviewed vision lane",
            )
        )
    if pointer_lane is None or pointer_lane.review_state not in REVIEWED_STATES:
        errors.append(
            error_factory(
                path,
                f"Step '{step_id}' pointer fallback for target '{target}' requires reviewed pointer lane",
            )
        )
    return errors


def vision_lane_errors(locator_set: LocatorSet, ci: bool, *, error_factory: ErrorFactory) -> tuple[list[dict[str, str]], int]:
    errors: list[dict[str, str]] = []
    checked = 0
    for target, locator in locator_set.locators.items():
        lane = locator.vision
        if lane is None:
            continue
        checked += 1
        if not has_vision_selector(lane.selectors):
            errors.append(error_factory("locators.yaml", f"Vision lane for target '{target}' is missing a selector"))
        if ci and lane.review_state not in REVIEWED_STATES:
            errors.append(error_factory("locators.yaml", f"Vision lane for target '{target}' is not reviewed"))
    return errors, checked


def coverage_entries(
    compiled: list[CompiledScenario],
    fixture: Mapping[str, object],
) -> list[dict[str, object]]:
    entries: list[dict[str, object]] = []
    for item in compiled:
        scenario_entries = evaluate_coverage(
            scenario=item.scenario.scenario_id,
            variantProfile=item.scenario.variantProfile,
            compiled_steps=item.steps,
            discovery_results=fixture,
        )
        entries.extend(coverage_entry_json(entry) for entry in scenario_entries)
    return entries


def coverage_entry_json(entry: CoverageEntry) -> dict[str, object]:
    return asdict(entry)


def expanded_steps(scenario: ScenarioDefinitionV1, flow_set: FlowSet) -> Iterable[object]:
    for step in scenario.steps:
        if step.action == "run_flow" and step.flow in flow_set.flows:
            yield from flow_set.flows[step.flow].steps
        elif step.action != "run_flow":
            yield step


def default_driver(scenario: ScenarioDefinitionV1, key: str) -> str | None:
    value = scenario.defaults.get(key)
    return value if isinstance(value, str) else None


def lane_for_driver(locator: LocatorDefinition, driver: str | None) -> LocatorLaneDefinition | None:
    if driver == "uia":
        return locator.uia
    if driver == VISION_DRIVER:
        return locator.vision
    if driver == POINTER_DRIVER:
        return locator.pointer
    return None


def has_vision_selector(selectors: Mapping[str, object]) -> bool:
    for key in selectors:
        normalized = str(key).lower()
        if normalized in {"region", "regions", "text"} or "template" in normalized:
            return True
    return False
