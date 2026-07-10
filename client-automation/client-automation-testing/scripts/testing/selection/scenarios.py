from __future__ import annotations

from pathlib import Path
from typing import Iterable, Mapping

from scripts.client_automation_contracts import (
    CompiledStep,
    FlowSet,
    LocatorSet,
    ScenarioDefinitionV1,
    compile_dry_run,
    compute_source_hashes,
    load_flow_set_yaml,
    load_locator_set_yaml,
    load_scenario_yaml,
)
from scripts.testing.common import LoadedSource, error, read_source, relative_name


def load_and_compile_selected(
    root: Path,
    scenario: str | None,
    all_scenarios: bool,
    business_domain: str | None = None,
) -> dict[str, object]:
    if not root.is_dir():
        return {"compiled": [], "source_hashes": {}, "errors": [error(str(root), "automation root is missing or not a directory")]}

    required = (_read_required(root, "locators.yaml"), _read_required(root, "flows.yaml"))
    errors = [item_error for source, item_error in required if item_error is not None]
    if errors:
        return {"compiled": [], "source_hashes": {}, "errors": errors}

    locator_source = required[0][0]
    flow_source = required[1][0]
    assert locator_source is not None
    assert flow_source is not None

    scenario_sources, scenario_errors = _selected_scenarios(root, scenario, all_scenarios)
    errors.extend(scenario_errors)
    if errors:
        return {"compiled": [], "source_hashes": {}, "errors": errors}

    try:
        locator_set = load_locator_set_yaml(locator_source.text)
    except ValueError as exc:
        errors.append(error(locator_source.relative_path, str(exc)))
        locator_set = None
    try:
        flow_set = load_flow_set_yaml(flow_source.text)
    except ValueError as exc:
        errors.append(error(flow_source.relative_path, str(exc)))
        flow_set = None
    if errors or locator_set is None or flow_set is None:
        return {"compiled": [], "source_hashes": {}, "errors": errors}

    compiled = []
    for scenario_source in scenario_sources:
        try:
            loaded_scenario = load_scenario_yaml(scenario_source.text)
            if business_domain is not None and scenario_business_domain(loaded_scenario) != business_domain:
                continue
            structural_errors = _structural_errors(loaded_scenario, flow_set, locator_set, scenario_source.relative_path)
            if structural_errors:
                errors.extend(structural_errors)
                continue
            compiled.append(
                {
                    "source": scenario_source,
                    "scenario": loaded_scenario,
                    "steps": compile_dry_run(
                        scenario=loaded_scenario,
                        flow_set=flow_set,
                        locator_set=locator_set,
                    ),
                }
            )
        except ValueError as exc:
            errors.append(error(scenario_source.relative_path, str(exc)))

    if business_domain is not None and not compiled and not errors:
        errors.append(error("business-domain", f"no scenarios matched business domain '{business_domain}'"))

    sources = {locator_source.relative_path: locator_source.text, flow_source.relative_path: flow_source.text}
    sources.update({source.relative_path: source.text for source in scenario_sources})
    return {"compiled": compiled, "source_hashes": dict(compute_source_hashes(sources)), "errors": errors}


def scenario_business_domain(scenario: ScenarioDefinitionV1) -> str | None:
    for source in (scenario.metadata, scenario.policy):
        value = source.get("businessDomain") if isinstance(source, Mapping) else None
        if isinstance(value, str) and value:
            return value
    return None


def compile_payload(compiled: list[dict[str, object]], source_hashes: Mapping[str, str]) -> dict[str, object]:
    scenarios = [_scenario_ir(item, source_hashes) for item in compiled]
    if len(scenarios) == 1:
        payload = scenarios[0]
        payload.update({"status": "passed", "command": "compile"})
        return payload
    return {"status": "passed", "command": "compile", "scenario_count": len(scenarios), "scenarios": scenarios}


def _structural_errors(
    scenario: ScenarioDefinitionV1,
    flow_set: FlowSet,
    locator_set: LocatorSet,
    path: str,
) -> list[dict[str, str]]:
    errors: list[dict[str, str]] = []
    for step in scenario.steps:
        if step.action == "run_flow":
            if not step.flow:
                errors.append(error(path, f"Step '{step.stepId}' is missing flow"))
                continue
            flow = flow_set.flows.get(step.flow)
            if flow is None:
                errors.append(error(path, f"Missing flow '{step.flow}'"))
                continue
            errors.extend(_missing_target_errors(flow.steps, locator_set, path))
            continue
        errors.extend(_missing_target_errors((step,), locator_set, path))
    return errors


def _missing_target_errors(steps: Iterable[object], locator_set: LocatorSet, path: str) -> list[dict[str, str]]:
    errors: list[dict[str, str]] = []
    for step in steps:
        if step.target is not None and step.target not in locator_set.locators:
            errors.append(error(path, f"Missing target locator '{step.target}'"))
    return errors


def _scenario_ir(item: Mapping[str, object], source_hashes: Mapping[str, str]) -> dict[str, object]:
    scenario = item["scenario"]
    steps = item["steps"]
    return {
        "scenarioId": scenario.scenario_id,
        "businessDomain": scenario_business_domain(scenario),
        "variantProfile": scenario.variantProfile,
        "steps": [_step_ir(step) for step in steps],
        "sourceHashes": dict(source_hashes),
    }


def _step_ir(step: CompiledStep) -> dict[str, object]:
    return {
        "stepId": step.stepId,
        "action": step.action,
        "target": step.target,
        "via": step.via,
        "fallbackVia": step.fallbackVia,
    }


def _read_required(root: Path, relative_path: str) -> tuple[LoadedSource | None, dict[str, str] | None]:
    path = root / relative_path
    if not path.is_file():
        return None, error(relative_path, f"missing required file: {relative_path}")
    return read_source(root, path), None


def _selected_scenarios(root: Path, scenario: str | None, all_scenarios: bool) -> tuple[list[LoadedSource], list[dict[str, str]]]:
    if scenario and all_scenarios:
        return [], [error("scenario", "choose --scenario or --all, not both")]
    if scenario:
        path = Path(scenario)
        path = path if path.is_absolute() else root / path
        if not path.is_file():
            return [], [error(relative_name(root, path), "scenario file is missing")]
        return [read_source(root, path)], []
    paths = sorted((root / "scenarios").glob("*.yaml")) if (root / "scenarios").is_dir() else []
    if not paths:
        return [], [error("scenarios", "no scenario YAML files found")]
    return [read_source(root, path) for path in paths], []
