from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Mapping, Sequence

import yaml

if __package__ in {None, ""}:
    repo_root = Path(__file__).resolve().parents[1]
    if str(repo_root) not in sys.path:
        sys.path.insert(0, str(repo_root))

from scripts.client_automation_contracts import (
    API_VERSION,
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
from scripts.client_automation_feedback import write_feedback
from scripts.client_automation_live import LiveRunConfig, execute_live_steps, _run_id as _live_run_id


SENSITIVE_KEY_RE = re.compile(r"(password|token|secret|apikey)", re.IGNORECASE)
TOKEN_LITERAL_RE = re.compile(
    r"(Bearer\s+[A-Za-z0-9._~+/=-]{20,}|[A-Za-z0-9._~+/=-]{32,})",
    re.IGNORECASE,
)
PLACEHOLDER_RE = re.compile(r"^(\$\{[^}]+\}|<[^>]+>|\{\{[^}]+\}\}|ENV_[A-Z0-9_]+|[A-Z][A-Z0-9_]{4,})$")
SCAN_FILENAMES = (
    "locators.yaml",
    "flows.yaml",
    "variants.yaml",
    "fallback-baseline.yaml",
    "waivers.yaml",
)
UIA_STATUSES = frozenset({"pass", "fail", "coverage-gap", "interactive-gap"})
VISION_STATUSES = frozenset({"pass", "fail"})
INTERACTIVE_ACTIONS = frozenset({"click", "fill", "invoke", "drag", "type", "read"})
VISUAL_PROOF_ACTIONS = frozenset({"wait", "assert", "screenshot", "wait_visible"})


@dataclass(frozen=True, slots=True)
class LoadedSource:
    path: Path
    relative_path: str
    text: str


@dataclass(frozen=True, slots=True)
class ValidationErrorItem:
    path: str
    message: str

    def to_json(self) -> dict[str, str]:
        return {"path": self.path, "message": self.message}


@dataclass(frozen=True, slots=True)
class _UnavailableLiveDriver:
    def perform(self, step: CompiledStep) -> Mapping[str, object]:
        return {
            "status": "failed",
            "reason": "live UIA driver is not available in this task",
            "feedbackStatus": "live-driver-unavailable",
            "requestedMapperAction": "inspect-live-step",
        }


def main(argv: Sequence[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    if args.command == "validate":
        return _validate_command(args)
    if args.command == "compile":
        return _compile_command(args)
    if args.command == "run":
        return _run_command(args)
    if args.command == "scan-secrets":
        return _scan_secrets_command(args)
    parser.error("missing command")
    return 2


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="client-automation-testing")
    subparsers = parser.add_subparsers(dest="command", required=True)

    validate = subparsers.add_parser("validate")
    _add_automation_root(validate)
    _add_scenario_selection(validate)
    validate.add_argument("--ci", action="store_true")
    validate.add_argument("--coverage-snapshot")

    compile_parser = subparsers.add_parser("compile")
    _add_automation_root(compile_parser)
    _add_scenario_selection(compile_parser)
    compile_parser.add_argument("--output")

    scan_secrets = subparsers.add_parser("scan-secrets")
    _add_automation_root(scan_secrets)
    scan_secrets.add_argument("--all", action="store_true")

    run = subparsers.add_parser("run")
    _add_automation_root(run)
    run.add_argument("--scenario", required=True)
    run.add_argument("--environment", required=True)
    run.add_argument("--runtime-config")
    run.add_argument("--output-dir")
    run.add_argument("--fixture")
    run.add_argument("--live", action="store_true")
    run.add_argument("--window-binding-id")
    run.add_argument("--feedback-output")
    return parser


def _add_automation_root(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--automation-root", required=True)


def _add_scenario_selection(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--scenario")
    parser.add_argument("--all", action="store_true")


def _validate_command(args: argparse.Namespace) -> int:
    result = _load_and_compile_selected(Path(args.automation_root), args.scenario, args.all)
    if result["errors"]:
        _emit(
            {
                "status": "failed",
                "command": "validate",
                "errors": result["errors"],
                "error_count": len(result["errors"]),
            }
        )
        return 1

    if args.ci and args.coverage_snapshot is None:
        _emit(_validate_freshness_error([_error("coverage-snapshot", "CI validation requires coverage snapshot")]))
        return 2

    if args.coverage_snapshot is not None:
        snapshot, snapshot_error = _load_coverage_snapshot(Path(args.coverage_snapshot))
        if snapshot_error is not None:
            _emit(_validate_freshness_error([snapshot_error]))
            return 2
        freshness_errors = _coverage_snapshot_freshness_errors(
            snapshot,
            compiled=result["compiled"],
            source_hashes=result["source_hashes"],
        )
        if freshness_errors:
            _emit(_validate_freshness_error(freshness_errors))
            return 2

    _emit(
        {
            "status": "passed",
            "command": "validate",
            "scenario_count": len(result["compiled"]),
            "error_count": 0,
        }
    )
    return 0


def _validate_freshness_error(errors: list[dict[str, str]]) -> dict[str, object]:
    return {
        "status": "failed",
        "command": "validate",
        "error_count": len(errors),
        "errors": errors,
    }


def _load_coverage_snapshot(path: Path) -> tuple[Mapping[str, object], dict[str, str] | None]:
    if not path.is_file():
        return {}, _error(str(path), "coverage snapshot is missing")
    try:
        text = path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        return {}, _error(str(path), "invalid coverage snapshot encoding")
    except OSError as exc:
        return {}, _error(str(path), f"failed to read coverage snapshot: {exc}")
    try:
        loaded = json.loads(text)
    except json.JSONDecodeError as exc:
        return {}, _error(str(path), f"invalid coverage snapshot JSON: {exc.msg}")
    if not isinstance(loaded, Mapping):
        return {}, _error(str(path), "coverage snapshot must be a JSON object")
    return loaded, None


def _coverage_snapshot_freshness_errors(
    snapshot: Mapping[str, object],
    *,
    compiled: object,
    source_hashes: object,
) -> list[dict[str, str]]:
    errors: list[dict[str, str]] = []
    snapshot_hashes = snapshot.get("sourceHashes")
    if not isinstance(snapshot_hashes, Mapping) or dict(snapshot_hashes) != dict(source_hashes):
        errors.append(_error("coverage-snapshot.sourceHashes", "coverage snapshot sourceHashes are stale"))

    if not _coverage_snapshot_variant_profiles_match(snapshot, compiled):
        errors.append(_error("coverage-snapshot.variantProfile", "coverage snapshot variantProfile is stale"))
    return errors


def _coverage_snapshot_variant_profiles_match(snapshot: Mapping[str, object], compiled: object) -> bool:
    current_profiles = _compiled_variant_profiles(compiled)
    if "variantProfile" in snapshot:
        return len(current_profiles) == 1 and all(
            profile == snapshot.get("variantProfile") for profile in current_profiles.values()
        )
    snapshot_profiles = _snapshot_scenario_variant_profiles(snapshot)
    return snapshot_profiles is not None and snapshot_profiles == current_profiles


def _snapshot_scenario_variant_profiles(snapshot: Mapping[str, object]) -> dict[str, str] | None:
    scenarios = snapshot.get("scenarios")
    if not isinstance(scenarios, list):
        return None

    profiles: dict[str, str] = {}
    for scenario in scenarios:
        if not isinstance(scenario, Mapping):
            return None
        scenario_id = scenario.get("scenarioId")
        variant_profile = scenario.get("variantProfile")
        if not isinstance(scenario_id, str) or not isinstance(variant_profile, str):
            return None
        if scenario_id in profiles:
            return None
        profiles[scenario_id] = variant_profile
    return profiles


def _compiled_variant_profiles(compiled: object) -> dict[str, object]:
    profiles: dict[str, object] = {}
    if not isinstance(compiled, list):
        return profiles
    for item in compiled:
        if not isinstance(item, Mapping):
            continue
        scenario = item.get("scenario")
        if isinstance(scenario, ScenarioDefinitionV1):
            profiles[scenario.scenario_id] = scenario.variantProfile
    return profiles


def _compile_command(args: argparse.Namespace) -> int:
    result = _load_and_compile_selected(Path(args.automation_root), args.scenario, args.all)
    if result["errors"]:
        _emit(
            {
                "status": "failed",
                "command": "compile",
                "errors": result["errors"],
                "error_count": len(result["errors"]),
            }
        )
        return 1

    payload = _compile_payload(result["compiled"], result["source_hashes"])
    if args.output:
        output_error = _write_output(Path(args.output), payload)
        if output_error is not None:
            _emit(
                {
                    "status": "failed",
                    "command": "compile",
                    "errors": [output_error],
                    "error_count": 1,
                }
            )
            return 1
    else:
        _emit(payload)
    return 0


def _run_command(args: argparse.Namespace) -> int:
    runtime_config, runtime_config_error = _load_runtime_config(args.runtime_config)
    if runtime_config_error is not None:
        _emit(
            _config_error_payload(
                "run",
                runtime_config_error,
                live=args.live,
                window_binding_id=args.window_binding_id,
            )
        )
        return 2

    if not args.live:
        fixture, fixture_error = _load_fixture(args.fixture)
        if fixture_error is not None:
            _emit(_config_error_payload("run", fixture_error))
            return 2
    else:
        fixture = None

    result = _load_and_compile_selected(Path(args.automation_root), args.scenario, False)
    if result["errors"]:
        payload = _compile_failure_result(
            environment=args.environment,
            scenario=args.scenario,
            source_hashes=result["source_hashes"],
            errors=result["errors"],
            live=args.live,
            window_binding_id=args.window_binding_id,
        )
        return _emit_or_write_run_result(args, payload, 1)

    compiled = result["compiled"]
    if len(compiled) != 1:
        payload = _compile_failure_result(
            environment=args.environment,
            scenario=args.scenario,
            source_hashes=result["source_hashes"],
            errors=[_error("scenario", "run requires exactly one compiled scenario")],
            live=args.live,
            window_binding_id=args.window_binding_id,
        )
        return _emit_or_write_run_result(args, payload, 1)

    if args.live:
        return _run_live_command(args, result, compiled[0])

    assert fixture is not None
    payload = _execute_fixture_run(
        compiled[0],
        source_hashes=result["source_hashes"],
        environment=args.environment,
        runtime_config=runtime_config,
        fixture=fixture,
    )
    exit_code = 0 if payload["ciVerdict"] == "pass" else 1
    return _emit_or_write_run_result(args, payload, exit_code)


def _run_live_command(
    args: argparse.Namespace,
    result: Mapping[str, object],
    compiled_item: Mapping[str, object],
) -> int:
    scenario = compiled_item["scenario"]
    steps = compiled_item["steps"]
    assert isinstance(scenario, ScenarioDefinitionV1)
    payload = execute_live_steps(
        steps=steps,
        scenario_id=scenario.scenario_id,
        environment=args.environment,
        source_hashes=result["source_hashes"],
        config=LiveRunConfig(window_binding_id=args.window_binding_id),
        driver=_live_driver_from_args(args),
    )
    feedback_events = payload.get("feedbackEvents")
    if args.feedback_output and isinstance(feedback_events, list) and feedback_events:
        try:
            write_feedback(
                Path(args.feedback_output),
                scenario_id=scenario.scenario_id,
                run_id=str(payload["runId"]),
                window_binding_id=args.window_binding_id or "",
                source_hashes=result["source_hashes"],
                events=feedback_events,
            )
        except (OSError, ValueError) as exc:
            _emit(
                _config_error_payload(
                    "run",
                    _error(args.feedback_output, f"failed to write feedback: {exc}"),
                    live=True,
                    window_binding_id=args.window_binding_id,
                )
            )
            return 2

    exit_code = 0 if payload["ciVerdict"] == "pass" else 1
    return _emit_or_write_run_result(args, payload, exit_code)


def _live_driver_from_args(args: argparse.Namespace):
    return _UnavailableLiveDriver()


def _scan_secrets_command(args: argparse.Namespace) -> int:
    root = Path(args.automation_root)
    if not root.is_dir():
        _emit(
            {
                "status": "failed",
                "command": "scan-secrets",
                "finding_count": 0,
                "findings": [],
                "config_error": {
                    "path": str(root),
                    "message": "automation root is missing or not a directory",
                },
            }
        )
        return 2

    findings: list[dict[str, object]] = []
    for source in _scan_sources(root):
        try:
            loaded = yaml.safe_load(source.text)
        except yaml.YAMLError as exc:
            findings.append(
                {
                    "path": source.relative_path,
                    "key": "",
                    "reason": "invalid YAML",
                    "message": str(exc),
                }
            )
            continue
        findings.extend(_secret_findings(source.relative_path, loaded))

    status = "failed" if findings else "passed"
    _emit({"status": status, "command": "scan-secrets", "finding_count": len(findings), "findings": findings})
    return 1 if findings else 0


def _load_runtime_config(path_text: str | None) -> tuple[Mapping[str, object], dict[str, str] | None]:
    if path_text is None:
        return {}, None

    path = Path(path_text)
    if not path.is_file():
        return {}, _error(str(path), "runtime config is missing")
    try:
        text = path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        return {}, _error(str(path), "invalid runtime config encoding")
    except OSError as exc:
        return {}, _error(str(path), f"failed to read runtime config: {exc}")
    try:
        loaded = yaml.safe_load(text)
    except yaml.YAMLError:
        return {}, _error(str(path), "invalid runtime config YAML")
    if not isinstance(loaded, Mapping):
        return {}, _error(str(path), "runtime config must be a YAML object")
    return loaded, None


def _load_fixture(fixture_text: str | None) -> tuple[Mapping[str, object], dict[str, str] | None]:
    if fixture_text is None:
        return {}, None
    try:
        loaded = json.loads(fixture_text)
    except json.JSONDecodeError as exc:
        return {}, _error("fixture", f"invalid fixture JSON: {exc.msg}")
    if not isinstance(loaded, Mapping):
        return {}, _error("fixture", "fixture must be a JSON object")
    steps = loaded.get("steps", {})
    if not isinstance(steps, Mapping):
        return {}, _error("fixture.steps", "fixture steps must be a JSON object")
    for step_id, facts in steps.items():
        if not isinstance(facts, Mapping):
            return {}, _error(f"fixture.steps.{step_id}", "step fixture must be a JSON object")
        uia_status = facts.get("uia", "pass")
        if uia_status not in UIA_STATUSES:
            return {}, _error(f"fixture.steps.{step_id}.uia", f"unsupported UIA status '{uia_status}'")
        vision_status = facts.get("vision")
        if vision_status is not None and vision_status not in VISION_STATUSES:
            return {}, _error(f"fixture.steps.{step_id}.vision", f"unsupported vision status '{vision_status}'")
    return loaded, None


def _execute_fixture_run(
    compiled_item: Mapping[str, object],
    *,
    source_hashes: Mapping[str, str],
    environment: str,
    runtime_config: Mapping[str, object],
    fixture: Mapping[str, object],
) -> dict[str, object]:
    scenario = compiled_item["scenario"]
    steps = compiled_item["steps"]
    assert isinstance(scenario, ScenarioDefinitionV1)
    step_facts = _fixture_step_facts(fixture)

    step_results: list[dict[str, object]] = []
    fallbacks: list[dict[str, object]] = []
    coverage_gaps: list[dict[str, object]] = []
    failure_status: str | None = None
    automation_health = "healthy"
    used_visual_fallback = False

    for step in steps:
        assert isinstance(step, CompiledStep)
        facts = step_facts.get(step.stepId, {})
        uia_status = str(facts.get("uia", "pass"))
        vision_status = facts.get("vision")
        step_result = _base_step_result(step, uia_status, vision_status)

        if uia_status == "pass":
            step_result["status"] = "passed"
        elif uia_status == "fail":
            step_result["status"] = "failed"
            failure_status = failure_status or "failed"
            automation_health = "failed"
        elif uia_status == "interactive-gap" or (
            uia_status == "coverage-gap" and step.action in INTERACTIVE_ACTIONS
        ):
            step_result["status"] = "failed-uia-action-required"
            coverage_gaps.append(_coverage_gap(scenario.scenario_id, step, uia_status, "uia-action-required"))
            failure_status = failure_status or "failed-uia-action-required"
            if automation_health != "failed":
                automation_health = "blocked"
        elif _can_use_visual_fallback(step) and vision_status == "pass":
            step_result["status"] = "passed-with-visual-fallback"
            used_visual_fallback = True
            coverage_gaps.append(_coverage_gap(scenario.scenario_id, step, uia_status, "uia-coverage-gap"))
            fallbacks.append(_fallback_entry(scenario.scenario_id, step, uia_status, str(vision_status)))
        else:
            step_result["status"] = "failed-coverage"
            coverage_gaps.append(_coverage_gap(scenario.scenario_id, step, uia_status, "uia-coverage-gap"))
            failure_status = failure_status or "failed-coverage"
            if automation_health != "failed":
                automation_health = "blocked"
        step_results.append(step_result)

    if failure_status is not None:
        status = failure_status
        execution_status = "failed"
        ci_verdict = "fail"
    elif used_visual_fallback:
        status = "passed-with-visual-fallback"
        execution_status = "passed"
        automation_health = "known-fallback"
        ci_verdict = "pass"
    else:
        status = "passed"
        execution_status = "passed"
        ci_verdict = "pass"

    return {
        "apiVersion": API_VERSION,
        "command": "run",
        "runId": _run_id(scenario.scenario_id, environment, source_hashes),
        "scenarioId": scenario.scenario_id,
        "status": status,
        "executionStatus": execution_status,
        "automationHealth": automation_health,
        "ciVerdict": ci_verdict,
        "environment": environment,
        "steps": step_results,
        "fallbacks": fallbacks,
        "coverageGaps": coverage_gaps,
        "artifacts": [],
        "diagnostics": {
            "sourceHashes": dict(source_hashes),
            "runtimeConfigLoaded": bool(runtime_config),
            "fixtureProvided": bool(fixture),
        },
        "redaction": {"enabled": True, "ruleset": API_VERSION},
    }


def _fixture_step_facts(fixture: Mapping[str, object]) -> Mapping[str, Mapping[str, object]]:
    steps = fixture.get("steps", {})
    if not isinstance(steps, Mapping):
        return {}
    return {
        str(step_id): facts
        for step_id, facts in steps.items()
        if isinstance(facts, Mapping)
    }


def _base_step_result(
    step: CompiledStep,
    uia_status: str,
    vision_status: object,
) -> dict[str, object]:
    result: dict[str, object] = {
        "stepId": step.stepId,
        "action": step.action,
        "via": step.via,
        "fallbackVia": step.fallbackVia,
        "uiaStatus": uia_status,
    }
    if vision_status is not None:
        result["visionStatus"] = vision_status
    return result


def _can_use_visual_fallback(step: CompiledStep) -> bool:
    return step.fallbackVia == "vision" and step.action in VISUAL_PROOF_ACTIONS


def _coverage_gap(
    scenario_id: str,
    step: CompiledStep,
    uia_status: str,
    reason: str,
) -> dict[str, object]:
    return {
        "scenarioId": scenario_id,
        "stepId": step.stepId,
        "action": step.action,
        "driver": "uia",
        "fallbackDriver": step.fallbackVia,
        "uiaStatus": uia_status,
        "reason": reason,
    }


def _fallback_entry(
    scenario_id: str,
    step: CompiledStep,
    uia_status: str,
    vision_status: str,
) -> dict[str, object]:
    return {
        "scenarioId": scenario_id,
        "stepId": step.stepId,
        "action": step.action,
        "from": "uia",
        "to": "vision",
        "uiaStatus": uia_status,
        "visionStatus": vision_status,
        "reason": "uia-coverage-gap",
    }


def _compile_failure_result(
    *,
    environment: str,
    scenario: str,
    source_hashes: Mapping[str, str],
    errors: object,
    live: bool = False,
    window_binding_id: str | None = None,
) -> dict[str, object]:
    scenario_id = Path(scenario).stem if scenario else ""
    run_id = _live_run_id(scenario_id, environment, source_hashes) if live else _run_id(scenario_id, environment, source_hashes)
    payload = {
        "apiVersion": API_VERSION,
        "command": "run",
        "runId": run_id,
        "scenarioId": scenario_id,
        "status": "failed",
        "executionStatus": "failed",
        "automationHealth": "blocked",
        "ciVerdict": "fail",
        "environment": environment,
        "steps": [],
        "fallbacks": [],
        "coverageGaps": [],
        "artifacts": [],
        "diagnostics": {
            "errors": errors,
            "sourceHashes": dict(source_hashes),
        },
        "redaction": {"enabled": True, "ruleset": API_VERSION},
    }
    if live:
        payload.update(
            {
                "mode": "live",
                "windowBindingId": window_binding_id,
                "physicalInput": {"used": False},
                "feedbackEvents": [],
            }
        )
    return payload


def _run_id(scenario_id: str, environment: str, source_hashes: Mapping[str, str]) -> str:
    digest_input = {
        "environment": environment,
        "scenarioId": scenario_id,
        "sourceHashes": dict(source_hashes),
    }
    digest = hashlib.sha256(json.dumps(digest_input, sort_keys=True).encode("utf-8")).hexdigest()
    return f"run-{digest[:16]}"


def _emit_or_write_run_result(args: argparse.Namespace, payload: Mapping[str, object], exit_code: int) -> int:
    if args.output_dir:
        output_error = _write_output(Path(args.output_dir) / "result.json", payload)
        if output_error is not None:
            _emit(_config_error_payload("run", output_error))
            return 2
    else:
        _emit(payload)
    return exit_code


def _config_error_payload(
    command: str,
    error: Mapping[str, str],
    *,
    live: bool = False,
    window_binding_id: str | None = None,
) -> dict[str, object]:
    payload = {
        "status": "failed",
        "command": command,
        "config_error": dict(error),
    }
    if live:
        payload.update(
            {
                "mode": "live",
                "windowBindingId": window_binding_id,
                "physicalInput": {"used": False},
                "feedbackEvents": [],
            }
        )
    return payload


def _load_and_compile_selected(root: Path, scenario: str | None, all_scenarios: bool) -> dict[str, object]:
    if not root.is_dir():
        return {"compiled": [], "source_hashes": {}, "errors": [_error(str(root), "automation root is missing or not a directory")]}

    required = (_read_required(root, "locators.yaml"), _read_required(root, "flows.yaml"))
    errors = [error for source, error in required if error is not None]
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
        errors.append(_error(locator_source.relative_path, str(exc)))
        locator_set = None
    try:
        flow_set = load_flow_set_yaml(flow_source.text)
    except ValueError as exc:
        errors.append(_error(flow_source.relative_path, str(exc)))
        flow_set = None
    if errors or locator_set is None or flow_set is None:
        return {"compiled": [], "source_hashes": {}, "errors": errors}

    compiled = []
    for scenario_source in scenario_sources:
        try:
            loaded_scenario = load_scenario_yaml(scenario_source.text)
            structural_errors = _structural_errors(loaded_scenario, flow_set, locator_set, scenario_source.relative_path)
            if structural_errors:
                errors.extend(structural_errors)
                continue
            compiled_steps = compile_dry_run(
                scenario=loaded_scenario,
                flow_set=flow_set,
                locator_set=locator_set,
            )
            compiled.append(
                {
                    "source": scenario_source,
                    "scenario": loaded_scenario,
                    "steps": compiled_steps,
                }
            )
        except ValueError as exc:
            errors.append(_error(scenario_source.relative_path, str(exc)))

    sources = {locator_source.relative_path: locator_source.text, flow_source.relative_path: flow_source.text}
    sources.update({source.relative_path: source.text for source in scenario_sources})
    return {"compiled": compiled, "source_hashes": dict(compute_source_hashes(sources)), "errors": errors}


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
                errors.append(_error(path, f"Step '{step.stepId}' is missing flow"))
                continue
            flow = flow_set.flows.get(step.flow)
            if flow is None:
                errors.append(_error(path, f"Missing flow '{step.flow}'"))
                continue
            errors.extend(_missing_target_errors(flow.steps, locator_set, path))
            continue
        errors.extend(_missing_target_errors((step,), locator_set, path))
    return errors


def _missing_target_errors(steps: Iterable[object], locator_set: LocatorSet, path: str) -> list[dict[str, str]]:
    errors: list[dict[str, str]] = []
    for step in steps:
        if step.target is not None and step.target not in locator_set.locators:
            errors.append(_error(path, f"Missing target locator '{step.target}'"))
    return errors


def _compile_payload(compiled: list[dict[str, object]], source_hashes: Mapping[str, str]) -> dict[str, object]:
    scenarios = [_scenario_ir(item, source_hashes) for item in compiled]
    if len(scenarios) == 1:
        payload = scenarios[0]
        payload.update({"status": "passed", "command": "compile"})
        return payload
    return {"status": "passed", "command": "compile", "scenario_count": len(scenarios), "scenarios": scenarios}


def _write_output(path: Path, payload: Mapping[str, object]) -> dict[str, str] | None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(_json_text(payload), encoding="utf-8")
    except OSError as exc:
        return _error(str(path), f"failed to write output: {exc}")
    return None


def _scenario_ir(item: Mapping[str, object], source_hashes: Mapping[str, str]) -> dict[str, object]:
    scenario = item["scenario"]
    steps = item["steps"]
    return {
        "scenarioId": scenario.scenario_id,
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
        return None, _error(relative_path, f"missing required file: {relative_path}")
    return _read_source(root, path), None


def _selected_scenarios(root: Path, scenario: str | None, all_scenarios: bool) -> tuple[list[LoadedSource], list[dict[str, str]]]:
    if scenario and all_scenarios:
        return [], [_error("scenario", "choose --scenario or --all, not both")]
    if scenario:
        path = Path(scenario)
        path = path if path.is_absolute() else root / path
        if not path.is_file():
            return [], [_error(_relative_name(root, path), "scenario file is missing")]
        return [_read_source(root, path)], []
    paths = sorted((root / "scenarios").glob("*.yaml")) if (root / "scenarios").is_dir() else []
    if not paths:
        return [], [_error("scenarios", "no scenario YAML files found")]
    return [_read_source(root, path) for path in paths], []


def _scan_sources(root: Path) -> Iterable[LoadedSource]:
    for name in SCAN_FILENAMES:
        path = root / name
        if path.is_file():
            yield _read_source(root, path)
    scenario_root = root / "scenarios"
    if scenario_root.is_dir():
        for path in sorted(scenario_root.glob("*.yaml")):
            yield _read_source(root, path)


def _read_source(root: Path, path: Path) -> LoadedSource:
    return LoadedSource(path=path, relative_path=_relative_name(root, path), text=path.read_text(encoding="utf-8"))


def _relative_name(root: Path, path: Path) -> str:
    try:
        return path.relative_to(root).as_posix()
    except ValueError:
        return path.as_posix()


def _secret_findings(relative_path: str, value: object) -> list[dict[str, object]]:
    findings: list[dict[str, object]] = []
    _collect_secret_findings(relative_path, value, (), findings)
    return findings


def _collect_secret_findings(
    relative_path: str,
    value: object,
    key_path: tuple[str, ...],
    findings: list[dict[str, object]],
) -> None:
    if isinstance(value, Mapping):
        if _is_secret_ref(value):
            return
        for key, nested in value.items():
            _collect_secret_findings(relative_path, nested, (*key_path, str(key)), findings)
        return
    if isinstance(value, list):
        for index, nested in enumerate(value):
            _collect_secret_findings(relative_path, nested, (*key_path, str(index)), findings)
        return
    if not isinstance(value, str):
        return

    key = ".".join(key_path)
    if _is_placeholder(value):
        return
    if key_path and SENSITIVE_KEY_RE.search(key_path[-1]):
        findings.append(_finding(relative_path, key, "sensitive key contains inline scalar"))
        return
    if TOKEN_LITERAL_RE.search(value):
        findings.append(_finding(relative_path, key, "secret-looking literal"))


def _is_secret_ref(value: Mapping[object, object]) -> bool:
    return set(value.keys()) == {"secretRef"} and isinstance(value.get("secretRef"), str)


def _is_placeholder(value: str) -> bool:
    stripped = value.strip()
    return not stripped or bool(PLACEHOLDER_RE.match(stripped))


def _finding(relative_path: str, key: str, reason: str) -> dict[str, object]:
    return {"path": relative_path, "key": key, "reason": reason}


def _error(path: str, message: str) -> dict[str, str]:
    return ValidationErrorItem(path=path, message=message).to_json()


def _emit(payload: Mapping[str, object]) -> None:
    print(_json_text(payload))


def _json_text(payload: Mapping[str, object]) -> str:
    return json.dumps(payload, sort_keys=True, indent=2)


if __name__ == "__main__":
    sys.exit(main())
