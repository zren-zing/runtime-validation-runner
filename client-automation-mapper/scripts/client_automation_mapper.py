from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Iterable, Mapping, Sequence

import yaml

if __package__ in {None, ""}:
    repo_root = Path(__file__).resolve().parents[1]
    if str(repo_root) not in sys.path:
        sys.path.insert(0, str(repo_root))

from scripts.client_automation_contracts import (
    API_VERSION,
    FlowSet,
    LocatorDefinition,
    LocatorLaneDefinition,
    LocatorSet,
    ReviewState,
    ScenarioDefinitionV1,
    VISION_DRIVER,
    compile_dry_run,
    load_flow_set_yaml,
    load_locator_set_yaml,
    load_scenario_yaml,
)
from scripts.client_automation_coverage import CoverageEntry, evaluate_coverage
from scripts.client_automation_feedback import load_feedback, map_patch_from_feedback


PASSING_COVERAGE_STATUSES = frozenset(
    {"covered", "covered-by-vision-fallback", "weak-coverage"}
)
REVIEWED_STATES = frozenset({ReviewState.REVIEWED, ReviewState.CI_APPROVED})


@dataclass(frozen=True, slots=True)
class LoadedSource:
    path: Path
    relative_path: str
    text: str


@dataclass(frozen=True, slots=True)
class CompiledScenario:
    source: LoadedSource
    scenario: ScenarioDefinitionV1
    steps: tuple[object, ...]


def main(argv: Sequence[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    if args.command == "discover-uia":
        return _discover_uia_command(args)
    if args.command == "discover-vision":
        return _discover_vision_command(args)
    if args.command == "capture-session":
        return _capture_session_command(args)
    if args.command == "capture-state":
        return _capture_state_command(args)
    if args.command == "apply-feedback":
        return _apply_feedback_command(args)
    if args.command == "validate":
        return _validate_command(args)
    if args.command == "assess-uia-coverage":
        return _assess_uia_coverage_command(args)
    if args.command == "validate-vision":
        return _validate_vision_command(args)
    if args.command == "mark-reviewed":
        return _mark_reviewed_command(args)
    if args.command == "doctor":
        return _doctor_command(args)
    if args.command == "scrub-evidence":
        return _scrub_evidence_command(args)
    parser.error("missing command")
    return 2


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="client-automation-mapper")
    subparsers = parser.add_subparsers(dest="command", required=True)

    validate = subparsers.add_parser("validate")
    _add_automation_root(validate)
    _add_scenario_selection(validate)
    validate.add_argument("--ci", action="store_true")

    discover_uia = subparsers.add_parser("discover-uia")
    _add_automation_root(discover_uia)
    discover_uia.add_argument("--exe")
    discover_uia.add_argument("--pid", type=int)
    discover_uia.add_argument("--process-name")
    discover_uia.add_argument("--window-binding")
    discover_uia.add_argument("--fixture")
    discover_uia.add_argument("--output")
    discover_uia.add_argument("--window-title")
    discover_uia.add_argument("--timeout-s", type=float, default=30.0)
    discover_uia.add_argument("--write-locators", action="store_true")

    discover_vision = subparsers.add_parser("discover-vision")
    _add_automation_root(discover_vision)
    discover_vision.add_argument("--window-binding", required=True)
    discover_vision.add_argument("--fixture")
    discover_vision.add_argument("--output")
    discover_vision.add_argument("--debug-retain-raw", action="store_true")

    capture_session = subparsers.add_parser("capture-session")
    _add_automation_root(capture_session)
    capture_session.add_argument("--exe")
    capture_session.add_argument("--pid", type=int)
    capture_session.add_argument("--process-name")
    capture_session.add_argument("--window-title")
    capture_session.add_argument("--interval-s", type=float, default=2.0)
    capture_session.add_argument("--timeout-s", type=float, default=30.0)
    capture_session.add_argument("--max-captures", type=int, default=0)
    capture_session.add_argument("--decision-script")
    capture_session.add_argument("--no-write-locators", action="store_true")

    capture_state = subparsers.add_parser("capture-state")
    _add_automation_root(capture_state)
    capture_state.add_argument("--fixture")
    capture_state.add_argument("--reason", required=True)
    capture_state.add_argument("--output", required=True)

    apply_feedback = subparsers.add_parser("apply-feedback")
    _add_automation_root(apply_feedback)
    apply_feedback.add_argument("--feedback", required=True)
    apply_feedback.add_argument("--output", required=True)

    assess = subparsers.add_parser("assess-uia-coverage")
    _add_automation_root(assess)
    _add_scenario_selection(assess)
    assess.add_argument("--fixture", required=True)
    assess.add_argument("--output")
    assess.add_argument("--window-binding")
    assess.add_argument("--ci", action="store_true")

    validate_vision = subparsers.add_parser("validate-vision")
    _add_automation_root(validate_vision)
    validate_vision.add_argument("--all", action="store_true")
    validate_vision.add_argument("--ci", action="store_true")
    validate_vision.add_argument("--discovery")

    scrub = subparsers.add_parser("scrub-evidence")
    _add_automation_root(scrub)
    mode = scrub.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true")
    mode.add_argument("--delete", action="store_true")

    mark_reviewed = subparsers.add_parser("mark-reviewed")
    _add_automation_root(mark_reviewed)
    mark_reviewed.add_argument("--target")
    mark_reviewed.add_argument("--lane")
    mark_reviewed.add_argument("--reviewer")
    mark_reviewed.add_argument("--flow")

    doctor = subparsers.add_parser("doctor")
    _add_automation_root(doctor)
    doctor.add_argument("--target")
    doctor.add_argument("--discovery")
    doctor.add_argument("--query")
    return parser


def _add_automation_root(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--automation-root", required=True)


def _add_scenario_selection(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--scenario")
    parser.add_argument("--all", action="store_true")


def _discover_uia_command(args: argparse.Namespace) -> int:
    selector, selector_error = _target_selector(args)
    fixture = None
    fixture_error = None
    if args.fixture:
        fixture, fixture_error = _load_fixture(Path(args.fixture))
    errors = [error for error in (selector_error, fixture_error) if error is not None]
    if selector is not None and selector["type"] == "window-binding":
        binding_error = _window_binding_error(str(selector["value"]), False)
        if binding_error is not None:
            errors.append(binding_error)
    if errors:
        payload = _discover_uia_payload("failed", selector, [], errors)
        _emit_or_write_failure(payload, args.output, "discover-uia")
        return 1

    try:
        candidates = (
            _fixture_sequence(fixture, "candidates")
            if fixture is not None
            else _discover_live_uia_candidates(
                selector=selector,
                window_title=args.window_title,
                timeout_s=args.timeout_s,
            )
        )
    except Exception as exc:
        payload = _discover_uia_payload("failed", selector, [], [_error("discover-uia", str(exc))])
        _emit_or_write_failure(payload, args.output, "discover-uia")
        return 1

    payload = _discover_uia_payload("passed", selector, candidates, [])
    locator_error = None
    if args.write_locators:
        locator_error = _write_generated_locators(Path(args.automation_root), candidates)
    if locator_error is not None:
        payload = _discover_uia_payload("failed", selector, candidates, [locator_error])
        _emit_or_write_failure(payload, args.output, "discover-uia")
        return 1
    write_error = _emit_or_write(payload, args.output)
    if write_error is not None:
        _emit(_discover_uia_payload("failed", selector, [], [write_error]))
        return 1
    return 0


def _discover_vision_command(args: argparse.Namespace) -> int:
    window_binding, binding_error = _load_window_binding(Path(args.window_binding))
    fixture, fixture_error = _load_fixture(Path(args.fixture)) if args.fixture else (None, _error("fixture", "discover-vision requires --fixture"))
    errors = [error for error in (binding_error, fixture_error) if error is not None]
    if errors:
        payload = _discover_vision_payload("failed", window_binding, args.debug_retain_raw, [], [], errors)
        _emit_or_write_failure(payload, args.output, "discover-vision")
        return 1

    candidates = _fixture_sequence(fixture, "candidates")
    artifacts = _fixture_sequence(fixture, "artifacts")
    privacy_errors = [] if args.debug_retain_raw else _restricted_artifact_errors(artifacts)
    if privacy_errors:
        payload = _discover_vision_payload(
            "failed",
            window_binding,
            args.debug_retain_raw,
            candidates,
            artifacts,
            privacy_errors,
        )
        _emit_or_write_failure(payload, args.output, "discover-vision")
        return 2

    payload = _discover_vision_payload(
        "passed",
        window_binding,
        args.debug_retain_raw,
        candidates,
        artifacts,
        [],
    )
    write_error = _emit_or_write(payload, args.output)
    if write_error is not None:
        _emit(_discover_vision_payload("failed", window_binding, args.debug_retain_raw, [], [], [write_error]))
        return 1
    return 0


def _capture_session_command(args: argparse.Namespace) -> int:
    selector, selector_error = _live_target_selector(args)
    if selector_error is not None:
        _emit(_capture_session_payload("failed", [], [selector_error]))
        return 1

    root = Path(args.automation_root)
    evidence_root = root / "evidence"
    decisions, decision_error = _load_capture_decisions(args.decision_script)
    if decision_error is not None:
        _emit(_capture_session_payload("failed", [], [decision_error]))
        return 1

    saved_pages = _load_existing_pages(root)
    seen_fingerprints = {
        str(page.get("fingerprint"))
        for page in saved_pages
        if page.get("fingerprint")
    }
    sample_count = 0
    try:
        sample_iter = _iter_capture_session_samples(
            selector=selector,
            window_title=args.window_title,
            timeout_s=args.timeout_s,
            interval_s=args.interval_s,
            max_captures=args.max_captures,
        )
        while True:
            try:
                candidates = next(sample_iter)
            except StopIteration:
                break
            except KeyboardInterrupt:
                break
            fingerprint = _fingerprint_candidates(candidates)
            if fingerprint in seen_fingerprints:
                continue
            sample_count += 1
            decision = _next_capture_decision(decisions, sample_count, candidates, fingerprint)
            action = str(decision.get("action", "save"))
            page_id = str(decision.get("pageId") or f"page-{sample_count:03d}")
            if action == "stop":
                break
            if action == "skip":
                seen_fingerprints.add(fingerprint)
                continue
            if action not in {"save", "merge"}:
                raise ValueError(f"unsupported capture decision action: {action}")

            evidence_path = evidence_root / f"{page_id}.uia.json"
            payload = _capture_page_payload(page_id, fingerprint, candidates)
            write_error = _write_json_file(evidence_path, payload)
            if write_error is not None:
                _emit(_capture_session_payload("failed", saved_pages, [write_error]))
                return 1
            if not args.no_write_locators:
                locator_error = _merge_generated_locators(root, candidates)
                if locator_error is not None:
                    _emit(_capture_session_payload("failed", saved_pages, [locator_error]))
                    return 1
            page_entry = {
                "pageId": page_id,
                "fingerprint": fingerprint,
                "candidateCount": len(candidates),
                "evidence": _relative_name(root, evidence_path),
                "action": action,
            }
            saved_pages.append(page_entry)
            seen_fingerprints.add(fingerprint)
            pages_error = _write_pages_yaml(root, saved_pages)
            if pages_error is not None:
                _emit(_capture_session_payload("failed", saved_pages, [pages_error]))
                return 1
    except KeyboardInterrupt:
        pass
    except Exception as exc:
        _emit(_capture_session_payload("failed", saved_pages, [_error("capture-session", str(exc))]))
        return 1

    _emit(_capture_session_payload("passed", saved_pages, []))
    return 0


def _capture_state_command(args: argparse.Namespace) -> int:
    if not args.fixture:
        _emit(
            {
                "command": "capture-state",
                "status": "failed",
                "errors": [_error("fixture", "capture-state requires --fixture for deterministic capture")],
            }
        )
        return 1

    fixture, fixture_error = _load_fixture(Path(args.fixture))
    if fixture_error is not None:
        _emit({"command": "capture-state", "status": "failed", "errors": [fixture_error]})
        return 1

    candidates = _fixture_sequence(fixture, "candidates")
    payload = {
        "command": "capture-state",
        "status": "passed",
        "reason": args.reason,
        "candidate_count": len(candidates),
        "candidates": candidates,
        "errors": [],
    }
    write_error = _write_json_file(Path(args.output), payload)
    if write_error is not None:
        _emit({"command": "capture-state", "status": "failed", "errors": [write_error]})
        return 1
    return 0


def _live_target_selector(args: argparse.Namespace) -> tuple[dict[str, str] | None, dict[str, str] | None]:
    selected = [
        ("exe", args.exe),
        ("pid", args.pid),
        ("process-name", args.process_name),
    ]
    present = [(kind, value) for kind, value in selected if value]
    if len(present) != 1:
        return None, _error("target-selector", "choose exactly one target selector: --exe, --pid, or --process-name")
    kind, value = present[0]
    return {"type": kind, "value": value}, None


def _load_existing_pages(root: Path) -> list[dict[str, object]]:
    path = root / "pages.yaml"
    if not path.is_file():
        return []
    payload, error = _load_yaml_mapping(path, "pages")
    if error is not None:
        return []
    pages = payload.get("pages")
    if not isinstance(pages, list):
        return []
    return [dict(page) for page in pages if isinstance(page, Mapping)]


def _apply_feedback_command(args: argparse.Namespace) -> int:
    feedback, error = load_feedback(Path(args.feedback))
    if error is not None:
        _emit({"command": "apply-feedback", "status": "failed", "errors": [error]})
        return 1
    freshness_error = _feedback_freshness_error(Path(args.automation_root), feedback)
    if freshness_error is not None:
        _emit({"command": "apply-feedback", "status": "failed", "errors": [freshness_error]})
        return 1
    payload = map_patch_from_feedback(feedback)
    write_error = _write_json_file(Path(args.output), payload)
    if write_error is not None:
        _emit({"command": "apply-feedback", "status": "failed", "errors": [write_error]})
        return 1
    return 0


def _feedback_freshness_error(root: Path, feedback: Mapping[str, object]) -> dict[str, str] | None:
    expected = feedback.get("sourceHashes")
    if expected is None:
        return _error("sourceHashes", "feedback requires sourceHashes")
    if not isinstance(expected, Mapping):
        return _error("sourceHashes", "feedback sourceHashes must be a mapping")

    current, error = _current_source_hashes(root)
    if error is not None:
        return error
    expected_paths = {str(path) for path in expected}
    current_paths = set(current)
    if expected_paths != current_paths:
        missing = sorted(current_paths - expected_paths)
        extra = sorted(expected_paths - current_paths)
        parts = []
        if missing:
            parts.append(f"missing: {', '.join(missing)}")
        if extra:
            parts.append(f"unknown: {', '.join(extra)}")
        return _error("sourceHashes", f"incomplete feedback sourceHashes ({'; '.join(parts)})")
    mismatches = [
        str(path)
        for path, expected_hash in sorted(expected.items())
        if current.get(str(path)) != expected_hash
    ]
    if mismatches:
        return _error("sourceHashes", f"stale feedback sourceHashes for: {', '.join(mismatches)}")
    return None


def _current_source_hashes(root: Path) -> tuple[dict[str, str], dict[str, str] | None]:
    if not root.is_dir():
        return {}, _error(str(root), "automation root is missing or not a directory")

    relative_paths = ["locators.yaml", "flows.yaml"]
    scenario_root = root / "scenarios"
    if scenario_root.is_dir():
        relative_paths.extend(
            path.relative_to(root).as_posix()
            for path in sorted(scenario_root.glob("*.yaml"))
        )

    hashes: dict[str, str] = {}
    for relative_path in relative_paths:
        path = root / relative_path
        if not path.is_file():
            return {}, _error(relative_path, f"missing required file: {relative_path}")
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            return {}, _error(relative_path, f"failed to read file: {exc}")
        hashes[relative_path] = f"sha256:{hashlib.sha256(text.encode('utf-8')).hexdigest()}"
    return hashes, None


def _validate_command(args: argparse.Namespace) -> int:
    result = _load_and_compile_selected(Path(args.automation_root), args.scenario, args.all)
    errors = list(result["errors"])
    if args.ci and not errors:
        errors.extend(_ci_review_errors(result["compiled"]))
    payload = {
        "command": "validate",
        "status": "failed" if errors else "passed",
        "errors": errors,
        "scenario_count": len(result["compiled"]),
    }
    _emit(payload)
    return 1 if errors else 0


def _assess_uia_coverage_command(args: argparse.Namespace) -> int:
    binding_error = _window_binding_error(args.window_binding, args.ci)
    if binding_error is not None:
        payload = _assess_payload("failed", [], [binding_error])
        _emit_or_write_failure(payload, args.output)
        return 2

    fixture, fixture_error = _load_fixture(Path(args.fixture))
    if fixture_error is not None:
        payload = _assess_payload("failed", [], [fixture_error])
        _emit_or_write_failure(payload, args.output)
        return 2

    result = _load_and_compile_selected(Path(args.automation_root), args.scenario, args.all)
    if result["errors"]:
        payload = _assess_payload("failed", [], result["errors"])
        _emit_or_write_failure(payload, args.output)
        return 2

    try:
        entries = _coverage_entries(result["compiled"], fixture)
    except ValueError as exc:
        payload = _assess_payload("failed", [], [_error(str(args.fixture), str(exc))])
        _emit_or_write_failure(payload, args.output)
        return 2

    blocking = [entry for entry in entries if entry["status"] not in PASSING_COVERAGE_STATUSES]
    payload = _assess_payload("failed" if blocking else "passed", entries, [])
    if blocking:
        payload["blocking_gap_count"] = len(blocking)
    write_error = _emit_or_write(payload, args.output)
    if write_error is not None:
        _emit(_assess_payload("failed", [], [write_error]))
        return 2
    return 1 if blocking else 0


def _validate_vision_command(args: argparse.Namespace) -> int:
    discovery_error = _discovery_error(args.discovery)
    if discovery_error is not None:
        _emit(
            {
                "command": "validate-vision",
                "status": "failed",
                "checked": 0,
                "errors": [discovery_error],
            }
        )
        return 1

    root = Path(args.automation_root)
    if args.all:
        result = _load_contracts_and_scenarios(root, None, True)
        errors = list(result["errors"])
        locator_set = result["locator_set"]
        flow_set = result["flow_set"]
        scenarios = result["scenarios"]
    else:
        locator_set, errors = _load_locator_set(root)
        flow_set = None
        scenarios = []

    checked = 0
    if locator_set is not None:
        vision_errors, checked = _vision_lane_errors(locator_set, args.ci)
        errors.extend(vision_errors)
    if args.ci and args.all:
        errors.extend(_ci_fallback_errors(scenarios, flow_set, locator_set))

    _emit(
        {
            "command": "validate-vision",
            "status": "failed" if errors else "passed",
            "checked": checked,
            "errors": errors,
        }
    )
    return 1 if errors else 0


def _scrub_evidence_command(args: argparse.Namespace) -> int:
    evidence_root = Path(args.automation_root) / "evidence"
    unsafe_error = _unsafe_evidence_root_error(evidence_root)
    if unsafe_error is not None:
        payload = {
            "command": "scrub-evidence",
            "status": "failed",
            "errors": [unsafe_error],
        }
        if args.check:
            payload["evidence"] = []
        else:
            payload["deleted"] = []
        _emit(payload)
        return 1

    files = _evidence_files(evidence_root)
    if args.check:
        _emit(
            {
                "command": "scrub-evidence",
                "status": "failed" if files else "passed",
                "evidence": [str(path) for path in files],
                "errors": [],
            }
        )
        return 1 if files else 0

    deleted, errors = _delete_evidence_files(evidence_root, files)
    _remove_empty_dirs(evidence_root)
    _emit(
        {
            "command": "scrub-evidence",
            "status": "failed" if deleted or errors else "passed",
            "deleted": [str(path) for path in deleted],
            "errors": errors,
        }
    )
    return 1 if deleted or errors else 0


def _mark_reviewed_command(args: argparse.Namespace) -> int:
    target = args.target
    lane = args.lane
    validation_errors = _mark_reviewed_argument_errors(target, lane)
    if validation_errors:
        payload = _mark_reviewed_payload(target, lane, args.reviewer, [], validation_errors, "failed")
        _emit(payload)
        return 1

    root = Path(args.automation_root)
    if lane == "flow":
        payload, exit_code = _mark_flow_reviewed(root, target, args.flow, args.reviewer)
    else:
        payload, exit_code = _mark_locator_reviewed(root, target, lane, args.reviewer)
    _emit(payload)
    return exit_code


def _doctor_command(args: argparse.Namespace) -> int:
    discovery_error = _discovery_error(args.discovery)
    if discovery_error is not None:
        _emit(_doctor_payload(args.target, args.query, [], [], [discovery_error], "failed"))
        return 1

    locator_set, errors = _load_locator_set(Path(args.automation_root))
    if errors:
        _emit(_doctor_payload(args.target, args.query, [], [], errors, "failed"))
        return 1

    findings: list[dict[str, str]] = []
    recommendations: list[str] = []
    target = args.target
    if target and locator_set is not None:
        locator = locator_set.locators.get(target)
        if locator is None:
            findings.append({"code": "locator-missing", "target": target})
            recommendations.append("add locator or change the flow")
        else:
            if locator.uia is None:
                findings.append({"code": "uia-not-exposed", "target": target})
                recommendations.append("improve UIA exposure")
            if locator.vision is not None and locator.vision.review_state not in REVIEWED_STATES:
                findings.append({"code": "vision-unreviewed", "target": target})
                recommendations.append("review vision fallback")

    _emit(_doctor_payload(target, args.query, findings, recommendations, [], "passed"))
    return 0


def _load_and_compile_selected(root: Path, scenario: str | None, all_scenarios: bool) -> dict[str, object]:
    result = _load_contracts_and_scenarios(root, scenario, all_scenarios)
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
            errors.append(_error(source.relative_path, str(exc)))
    return {"compiled": compiled, "errors": errors}


def _load_contracts_and_scenarios(
    root: Path,
    scenario: str | None,
    all_scenarios: bool,
) -> dict[str, object]:
    if not root.is_dir():
        return _contract_result(errors=[_error(str(root), "automation root is missing or not a directory")])

    locator_source, locator_error = _read_required(root, "locators.yaml")
    flow_source, flow_error = _read_required(root, "flows.yaml")
    scenario_sources, scenario_errors = _selected_scenarios(root, scenario, all_scenarios)
    errors = [error for error in (locator_error, flow_error) if error is not None]
    errors.extend(scenario_errors)
    if errors or locator_source is None or flow_source is None:
        return _contract_result(errors=errors)

    locator_set = None
    flow_set = None
    try:
        locator_set = load_locator_set_yaml(locator_source.text)
    except ValueError as exc:
        errors.append(_error(locator_source.relative_path, str(exc)))
    try:
        flow_set = load_flow_set_yaml(flow_source.text)
    except ValueError as exc:
        errors.append(_error(flow_source.relative_path, str(exc)))

    scenarios: list[tuple[LoadedSource, ScenarioDefinitionV1]] = []
    for source in scenario_sources:
        try:
            scenarios.append((source, load_scenario_yaml(source.text)))
        except ValueError as exc:
            errors.append(_error(source.relative_path, str(exc)))
    return _contract_result(locator_set=locator_set, flow_set=flow_set, scenarios=scenarios, errors=errors)


def _load_locator_set(root: Path) -> tuple[LocatorSet | None, list[dict[str, str]]]:
    if not root.is_dir():
        return None, [_error(str(root), "automation root is missing or not a directory")]
    locator_source, locator_error = _read_required(root, "locators.yaml")
    if locator_error is not None or locator_source is None:
        return None, [locator_error] if locator_error is not None else []
    try:
        return load_locator_set_yaml(locator_source.text), []
    except ValueError as exc:
        return None, [_error(locator_source.relative_path, str(exc))]


def _contract_result(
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


def _ci_review_errors(compiled: list[CompiledScenario]) -> list[dict[str, str]]:
    errors: list[dict[str, str]] = []
    for item in compiled:
        for step in item.steps:
            if step.locator is None:
                continue
            lane = _lane_for_driver(step.locator, step.via)
            if lane is not None and lane.review_state not in REVIEWED_STATES:
                errors.append(
                    _error(
                        item.source.relative_path,
                        f"Step '{step.stepId}' primary lane '{step.via}' for target '{step.target}' is not reviewed",
                    )
                )
            fallback = _lane_for_driver(step.locator, step.fallbackVia)
            if step.fallbackVia == VISION_DRIVER and (fallback is None or fallback.review_state not in REVIEWED_STATES):
                errors.append(
                    _error(
                        item.source.relative_path,
                        f"Step '{step.stepId}' vision fallback for target '{step.target}' is not reviewed",
                    )
                )
    return errors


def _ci_fallback_errors(
    scenarios: list[tuple[LoadedSource, ScenarioDefinitionV1]],
    flow_set: FlowSet | None,
    locator_set: LocatorSet | None,
) -> list[dict[str, str]]:
    if flow_set is None or locator_set is None:
        return []
    errors: list[dict[str, str]] = []
    for source, scenario in scenarios:
        for step in _expanded_steps(scenario, flow_set):
            fallback = step.fallbackVia if step.fallback_via_is_explicit else _default_driver(scenario, "fallbackVia")
            if fallback != VISION_DRIVER or step.target is None:
                continue
            locator = locator_set.locators.get(step.target)
            lane = locator.vision if locator is not None else None
            if lane is None or lane.review_state not in REVIEWED_STATES:
                errors.append(
                    _error(
                        source.relative_path,
                        f"Step '{step.stepId}' vision fallback for target '{step.target}' is not reviewed",
                    )
                )
    return errors


def _vision_lane_errors(locator_set: LocatorSet, ci: bool) -> tuple[list[dict[str, str]], int]:
    errors: list[dict[str, str]] = []
    checked = 0
    for target, locator in locator_set.locators.items():
        lane = locator.vision
        if lane is None:
            continue
        checked += 1
        if not _has_vision_selector(lane.selectors):
            errors.append(_error("locators.yaml", f"Vision lane for target '{target}' is missing a selector"))
        if ci and lane.review_state not in REVIEWED_STATES:
            errors.append(_error("locators.yaml", f"Vision lane for target '{target}' is not reviewed"))
    return errors, checked


def _coverage_entries(compiled: list[CompiledScenario], fixture: Mapping[str, object]) -> list[dict[str, object]]:
    entries: list[dict[str, object]] = []
    for item in compiled:
        scenario_entries = evaluate_coverage(
            scenario=item.scenario.scenario_id,
            variantProfile=item.scenario.variantProfile,
            compiled_steps=item.steps,
            discovery_results=fixture,
        )
        entries.extend(_coverage_entry_json(entry) for entry in scenario_entries)
    return entries


def _coverage_entry_json(entry: CoverageEntry) -> dict[str, object]:
    return asdict(entry)


def _load_fixture(path: Path) -> tuple[Mapping[str, object] | None, dict[str, str] | None]:
    if not path.is_file():
        return None, _error(str(path), "fixture file is missing")
    try:
        loaded = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        return None, _error(str(path), f"invalid fixture: {exc}")
    if not isinstance(loaded, Mapping):
        return None, _error(str(path), "fixture root must be a JSON object")
    return loaded, None


def _target_selector(args: argparse.Namespace) -> tuple[dict[str, str] | None, dict[str, str] | None]:
    selected = [
        ("exe", args.exe),
        ("pid", args.pid),
        ("process-name", args.process_name),
        ("window-binding", args.window_binding),
    ]
    present = [(kind, value) for kind, value in selected if value]
    if len(present) != 1:
        return None, _error("target-selector", "choose exactly one target selector: --exe, --process-name, or --window-binding")
    kind, value = present[0]
    return {"type": kind, "value": value}, None


def _fixture_sequence(fixture: Mapping[str, object] | None, key: str) -> list[object]:
    if fixture is None:
        return []
    value = fixture.get(key, [])
    return list(value) if isinstance(value, list) else []


def _discover_live_uia_candidates(
    *,
    selector: Mapping[str, object] | None,
    window_title: str | None,
    timeout_s: float,
) -> list[dict[str, object]]:
    if selector is None:
        raise ValueError("target selector is required")
    try:
        import uiautomation as auto
    except ImportError as exc:  # pragma: no cover - environment dependency
        raise RuntimeError("uiautomation is required for live discover-uia") from exc

    process: subprocess.Popen[str] | None = None
    selector_type = str(selector["type"])
    selector_value = str(selector["value"])
    try:
        if selector_type == "exe":
            exe_path = Path(selector_value).expanduser().resolve()
            if not exe_path.is_file():
                raise FileNotFoundError(f"application executable not found: {exe_path}")
            process = subprocess.Popen([str(exe_path)], cwd=str(exe_path.parent))
            window = _wait_for_uia_window(
                auto=auto,
                process_id=process.pid,
                title_pattern=window_title,
                timeout_s=timeout_s,
            )
        elif selector_type == "pid":
            window = _wait_for_uia_window(
                auto=auto,
                process_id=int(selector_value),
                title_pattern=window_title,
                timeout_s=timeout_s,
            )
        elif selector_type == "process-name":
            window = _wait_for_uia_window(
                auto=auto,
                process_name=selector_value,
                title_pattern=window_title,
                timeout_s=timeout_s,
            )
        else:
            raise ValueError("live discover-uia supports --exe, --pid, or --process-name")
        if window is None:
            raise RuntimeError("target window was not found")
        return _walk_uia_candidates(window)
    finally:
        if process is not None and process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)


def _iter_capture_session_samples(
    *,
    selector: Mapping[str, object] | None,
    window_title: str | None,
    timeout_s: float,
    interval_s: float,
    max_captures: int,
) -> Iterable[list[dict[str, object]]]:
    import time

    capture_count = 0
    while max_captures <= 0 or capture_count < max_captures:
        candidates = _discover_live_uia_candidates(
            selector=selector,
            window_title=window_title,
            timeout_s=timeout_s,
        )
        capture_count += 1
        yield candidates
        if max_captures > 0 and capture_count >= max_captures:
            break
        time.sleep(max(0.1, float(interval_s)))


def _load_capture_decisions(path_value: str | None) -> tuple[list[dict[str, object]] | None, dict[str, str] | None]:
    if path_value is None:
        return None, None
    path = Path(path_value)
    if not path.is_file():
        return None, _error(str(path), "decision script file is missing")
    decisions: list[dict[str, object]] = []
    try:
        for index, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            stripped = line.strip()
            if not stripped:
                continue
            loaded = json.loads(stripped)
            if not isinstance(loaded, dict):
                return None, _error(str(path), f"decision line {index} must be a JSON object")
            decisions.append(loaded)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        return None, _error(str(path), f"invalid decision script: {exc}")
    return decisions, None


def _next_capture_decision(
    decisions: list[dict[str, object]] | None,
    sample_count: int,
    candidates: Sequence[Mapping[str, object]],
    fingerprint: str,
) -> dict[str, object]:
    if decisions is not None:
        if sample_count > len(decisions):
            return {"action": "stop"}
        return decisions[sample_count - 1]

    print("")
    print(f"New UIA page/state detected: fingerprint={fingerprint} candidates={len(candidates)}")
    for candidate in candidates[:8]:
        print(
            "- "
            + str(candidate.get("target", ""))
            + " | "
            + str(candidate.get("automationId", ""))
            + " | "
            + str(candidate.get("name", ""))
            + " | "
            + str(candidate.get("controlType", ""))
        )
    raw_action = input("Action [save/skip/merge/stop] (save): ").strip().lower() or "save"
    if raw_action == "stop":
        return {"action": "stop"}
    if raw_action == "skip":
        return {"action": "skip"}
    page_id = input("Page id: ").strip()
    if not page_id:
        page_id = f"page-{sample_count:03d}"
    return {"action": raw_action, "pageId": _slug(page_id)}


def _fingerprint_candidates(candidates: Sequence[Mapping[str, object]]) -> str:
    stable_parts: list[str] = []
    for candidate in candidates:
        automation_id = str(candidate.get("automationId") or "")
        name = str(candidate.get("name") or "")
        control_type = str(candidate.get("controlType") or "")
        if automation_id or name or control_type:
            stable_parts.append(f"{automation_id}|{name}|{control_type}")
    digest = hashlib.sha256("\n".join(sorted(stable_parts)).encode("utf-8")).hexdigest()
    return f"sha256:{digest}"


def _capture_page_payload(
    page_id: str,
    fingerprint: str,
    candidates: Sequence[Mapping[str, object]],
) -> dict[str, object]:
    return {
        "apiVersion": API_VERSION,
        "kind": "UiaPageCapture",
        "pageId": page_id,
        "fingerprint": fingerprint,
        "capturedAt": datetime.now(UTC).isoformat(),
        "candidateCount": len(candidates),
        "candidates": list(candidates),
    }


def _write_pages_yaml(root: Path, pages: Sequence[Mapping[str, object]]) -> dict[str, str] | None:
    payload = {
        "apiVersion": API_VERSION,
        "kind": "PageCaptureSet",
        "metadata": {"id": "captured-pages"},
        "pages": list(pages),
    }
    return _write_yaml_mapping(root / "pages.yaml", payload)


def _merge_generated_locators(root: Path, candidates: Sequence[Mapping[str, object]]) -> dict[str, str] | None:
    path = root / "locators.yaml"
    if path.is_file():
        payload, error = _load_yaml_mapping(path, "locators")
        if error is not None:
            return error
    else:
        payload = {
            "apiVersion": API_VERSION,
            "kind": "LocatorSet",
            "metadata": {"id": "generated-locators"},
            "locators": {},
        }
    locators = payload.get("locators")
    if not isinstance(locators, dict):
        return _error("locators.yaml", "locators section must be a mapping")
    for candidate in candidates:
        selectors = candidate.get("selectors")
        if not isinstance(selectors, Mapping) or not selectors:
            continue
        target = str(candidate.get("target") or "")
        if not target or target in locators:
            continue
        locators[target] = {
            "uia": {
                "target": target,
                "selectors": dict(selectors),
                "reviewState": ReviewState.GENERATED.value,
            }
        }
    return _write_yaml_mapping(path, payload)


def _wait_for_uia_window(
    *,
    auto: object,
    timeout_s: float,
    process_id: int | None = None,
    process_name: str | None = None,
    title_pattern: str | None = None,
) -> object | None:
    import time

    deadline = time.monotonic() + max(0.1, float(timeout_s))
    while time.monotonic() < deadline:
        for window in _iter_top_level_uia_windows(auto):
            if _window_matches(window, process_id=process_id, process_name=process_name, title_pattern=title_pattern):
                return window
        time.sleep(0.2)
    return None


def _iter_top_level_uia_windows(auto: object) -> list[object]:
    root = auto.GetRootControl()
    children = getattr(root, "GetChildren", None)
    if not callable(children):
        return []
    try:
        return list(children())
    except Exception:
        return []


def _window_matches(
    window: object,
    *,
    process_id: int | None,
    process_name: str | None,
    title_pattern: str | None,
) -> bool:
    try:
        if process_id is not None and int(getattr(window, "ProcessId", 0) or 0) != int(process_id):
            return False
        if process_name:
            executable = str(getattr(window, "ProcessName", "") or "")
            if not executable or executable.lower() != process_name.lower():
                return False
        title = str(getattr(window, "Name", "") or "")
    except Exception:
        return False
    if not title_pattern:
        return True
    try:
        import re

        return re.search(title_pattern, title, flags=re.IGNORECASE) is not None
    except re.error:
        return title_pattern.lower() in title.lower()


def _walk_uia_candidates(window: object, *, max_nodes: int = 2000) -> list[dict[str, object]]:
    candidates: list[dict[str, object]] = []
    queue: list[tuple[object, str, int]] = [(window, "", 0)]
    visited = 0
    captured_at = datetime.now(UTC).isoformat()
    while queue and visited < max_nodes:
        control, parent_path, depth = queue.pop(0)
        visited += 1
        candidate = _uia_candidate(control, parent_path=parent_path, depth=depth, captured_at=captured_at)
        candidates.append(candidate)
        children = getattr(control, "GetChildren", None)
        if not callable(children):
            continue
        try:
            child_controls = list(children())
        except Exception:
            continue
        child_parent = str(candidate["path"])
        for child in child_controls:
            queue.append((child, child_parent, depth + 1))
    return candidates


def _uia_candidate(
    control: object,
    *,
    parent_path: str,
    depth: int,
    captured_at: str,
) -> dict[str, object]:
    automation_id = _safe_str_attr(control, "AutomationId")
    name = _safe_str_attr(control, "Name")
    control_type = _safe_str_attr(control, "ControlTypeName")
    path = _candidate_path(parent_path=parent_path, automation_id=automation_id, name=name, control_type=control_type, depth=depth)
    bounds = _safe_bounds(control)
    return {
        "target": _candidate_target(automation_id=automation_id, name=name, control_type=control_type, path=path),
        "automationId": automation_id,
        "name": name,
        "role": control_type,
        "controlType": control_type,
        "bounds": bounds,
        "visible": _safe_visible(control, bounds),
        "enabled": _safe_bool_attr(control, "IsEnabled"),
        "parentPath": parent_path,
        "path": path,
        "depth": depth,
        "processId": _safe_int_attr(control, "ProcessId"),
        "windowTitle": _safe_str_attr(control, "Name") if depth == 0 else "",
        "windowHandle": str(_safe_int_attr(control, "NativeWindowHandle") or ""),
        "capturedAt": captured_at,
        "selectors": _candidate_selectors(automation_id=automation_id, name=name, control_type=control_type),
        "reviewState": ReviewState.GENERATED.value,
    }


def _candidate_path(*, parent_path: str, automation_id: str, name: str, control_type: str, depth: int) -> str:
    label = automation_id or name or control_type or f"node-{depth}"
    normalized = _slug(label)[:80] or f"node-{depth}"
    return f"{parent_path}/{normalized}" if parent_path else normalized


def _candidate_target(*, automation_id: str, name: str, control_type: str, path: str) -> str:
    if automation_id:
        return _slug(automation_id)
    if name:
        return _slug(f"{name}.{control_type or 'control'}")
    return _slug(path)


def _candidate_selectors(*, automation_id: str, name: str, control_type: str) -> dict[str, str]:
    selectors: dict[str, str] = {}
    if automation_id:
        selectors["automationId"] = automation_id
    if name:
        selectors["name"] = name
    if control_type:
        selectors["controlType"] = control_type
    return selectors


def _slug(value: str) -> str:
    import re

    normalized = re.sub(r"[^A-Za-z0-9]+", "-", value.strip()).strip("-").lower()
    return normalized or "unnamed"


def _safe_str_attr(control: object, attr: str) -> str:
    try:
        return str(getattr(control, attr, "") or "")
    except Exception:
        return ""


def _safe_int_attr(control: object, attr: str) -> int | None:
    try:
        value = getattr(control, attr, None)
        return None if value is None else int(value)
    except Exception:
        return None


def _safe_bool_attr(control: object, attr: str) -> bool | None:
    try:
        value = getattr(control, attr, None)
        return None if value is None else bool(value)
    except Exception:
        return None


def _safe_bounds(control: object) -> dict[str, int]:
    try:
        rectangle = getattr(control, "BoundingRectangle", None)
        if rectangle is None:
            raise ValueError("missing BoundingRectangle")
        left = int(rectangle.left)
        top = int(rectangle.top)
        right = int(rectangle.right)
        bottom = int(rectangle.bottom)
        return {"x": left, "y": top, "width": max(0, right - left), "height": max(0, bottom - top)}
    except Exception:
        return {"x": 0, "y": 0, "width": 0, "height": 0}


def _safe_visible(control: object, bounds: Mapping[str, int]) -> bool:
    try:
        if bool(getattr(control, "IsOffscreen", False)):
            return False
    except Exception:
        pass
    return int(bounds.get("width", 0)) > 0 and int(bounds.get("height", 0)) > 0


def _write_generated_locators(root: Path, candidates: Sequence[Mapping[str, object]]) -> dict[str, str] | None:
    return _merge_generated_locators(root, candidates)


def _load_window_binding(path: Path) -> tuple[dict[str, str], dict[str, str] | None]:
    payload, error = _load_json_object(path, "window binding")
    if error is not None:
        return {}, error
    binding_id = payload.get("bindingId")
    if not isinstance(binding_id, str) or not binding_id:
        return {}, _error(str(path), "window binding requires bindingId")
    return {"bindingId": binding_id}, None


def _restricted_artifact_errors(artifacts: list[object]) -> list[dict[str, str]]:
    errors: list[dict[str, str]] = []
    for index, artifact in enumerate(artifacts):
        errors.extend(_restricted_artifact_errors_at(artifact, f"artifacts[{index}]"))
    return errors


def _restricted_artifact_errors_at(value: object, path: str) -> list[dict[str, str]]:
    if _is_restricted_artifact(value):
        return [_error(path, "privacy violation: restricted raw evidence requires --debug-retain-raw")]
    if isinstance(value, Mapping):
        errors: list[dict[str, str]] = []
        for key, nested in value.items():
            errors.extend(_restricted_artifact_errors_at(nested, f"{path}.{key}"))
        return errors
    if isinstance(value, list):
        errors = []
        for index, nested in enumerate(value):
            errors.extend(_restricted_artifact_errors_at(nested, f"{path}[{index}]"))
        return errors
    return []


def _is_restricted_artifact(value: object) -> bool:
    if not isinstance(value, Mapping):
        return False
    classification = str(value.get("classification", "")).lower()
    kind = str(value.get("kind", "")).lower()
    if classification == "restricted":
        return True
    return kind in {"raw-screenshot", "ocr-text", "uia-dump", "template-crop"} or kind.startswith("raw")


def _window_binding_error(path_value: str | None, ci: bool) -> dict[str, str] | None:
    if ci and path_value is None:
        return _error("window-binding", "CI assessment requires window binding")
    if path_value is None:
        return None
    payload, error = _load_json_object(Path(path_value), "window binding")
    if error is not None:
        return error
    if not isinstance(payload.get("bindingId"), str) or not payload["bindingId"]:
        return _error(str(path_value), "window binding requires bindingId")
    return None


def _discovery_error(path_value: str | None) -> dict[str, str] | None:
    if path_value is None:
        return None
    _, error = _load_json_object(Path(path_value), "discovery")
    return error


def _load_json_object(path: Path, label: str) -> tuple[Mapping[str, object], dict[str, str] | None]:
    if not path.is_file():
        return {}, _error(str(path), f"{label} file is missing")
    try:
        loaded = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        return {}, _error(str(path), f"invalid {label}: {exc}")
    if not isinstance(loaded, Mapping):
        return {}, _error(str(path), f"{label} root must be a JSON object")
    return loaded, None


def _load_yaml_mapping(path: Path, label: str) -> tuple[dict[str, object], dict[str, str] | None]:
    if not path.is_file():
        return {}, _error(path.name, f"missing required file: {path.name}")
    try:
        loaded = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as exc:
        return {}, _error(path.name, f"invalid {label}: {exc}")
    if not isinstance(loaded, dict):
        return {}, _error(path.name, f"{label} root must be a mapping")
    return loaded, None


def _write_yaml_mapping(path: Path, payload: Mapping[str, object]) -> dict[str, str] | None:
    try:
        path.write_text(yaml.safe_dump(dict(payload), sort_keys=False, allow_unicode=False), encoding="utf-8")
    except OSError as exc:
        return _error(path.name, f"failed to write file: {exc}")
    return None


def _write_json_file(path: Path, payload: Mapping[str, object]) -> dict[str, str] | None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(_json_text(payload), encoding="utf-8")
    except OSError as exc:
        return _error(str(path), f"failed to write file: {exc}")
    return None


def _mark_locator_reviewed(
    root: Path,
    target: str,
    lane: str,
    reviewer: str | None,
) -> tuple[dict[str, object], int]:
    path = root / "locators.yaml"
    payload, error = _load_yaml_mapping(path, "locators")
    if error is not None:
        return _mark_reviewed_payload(target, lane, reviewer, [], [error], "failed"), 1
    locators = payload.get("locators")
    if not isinstance(locators, dict):
        return _mark_reviewed_payload(target, lane, reviewer, [], [_error("locators.yaml", "locators section must be a mapping")], "failed"), 1
    locator = locators.get(target)
    if not isinstance(locator, dict):
        return _mark_reviewed_payload(target, lane, reviewer, [], [_error("locators.yaml", f"target not found: {target}")], "failed"), 1
    lane_payload = locator.get(lane)
    if not isinstance(lane_payload, dict):
        return _mark_reviewed_payload(target, lane, reviewer, [], [_error("locators.yaml", f"lane not found: {lane}")], "failed"), 1

    _mark_reviewed_state(lane_payload)
    write_error = _write_yaml_mapping(path, payload)
    if write_error is not None:
        return _mark_reviewed_payload(target, lane, reviewer, [], [write_error], "failed"), 1
    updated = [{"path": "locators.yaml", "target": target, "lane": lane}]
    return _mark_reviewed_payload(target, lane, reviewer, updated, [], "passed"), 0


def _mark_flow_reviewed(
    root: Path,
    target: str,
    flow: str | None,
    reviewer: str | None,
) -> tuple[dict[str, object], int]:
    lane = "flow"
    if not flow:
        return _mark_reviewed_payload(target, lane, reviewer, [], [_error("flow", "lane flow requires --flow")], "failed"), 1
    path = root / "flows.yaml"
    payload, error = _load_yaml_mapping(path, "flows")
    if error is not None:
        return _mark_reviewed_payload(target, lane, reviewer, [], [error], "failed"), 1
    flows = payload.get("flows")
    if not isinstance(flows, dict):
        return _mark_reviewed_payload(target, lane, reviewer, [], [_error("flows.yaml", "flows section must be a mapping")], "failed"), 1
    flow_payload = flows.get(flow)
    if not isinstance(flow_payload, dict):
        return _mark_reviewed_payload(target, lane, reviewer, [], [_error("flows.yaml", f"flow not found: {flow}")], "failed"), 1

    if not _flow_contains_target(flow_payload, target):
        return _mark_reviewed_payload(target, lane, reviewer, [], [_error("flows.yaml", f"target not found in flow: {target}")], "failed"), 1

    _mark_reviewed_state(flow_payload)
    write_error = _write_yaml_mapping(path, payload)
    if write_error is not None:
        return _mark_reviewed_payload(target, lane, reviewer, [], [write_error], "failed"), 1
    updated = [{"path": "flows.yaml", "target": target, "lane": lane, "flow": flow}]
    return _mark_reviewed_payload(target, lane, reviewer, updated, [], "passed"), 0


def _mark_reviewed_state(payload: dict[str, object]) -> None:
    if payload.get("reviewState") != ReviewState.CI_APPROVED.value:
        payload["reviewState"] = ReviewState.REVIEWED.value


def _flow_contains_target(flow_payload: Mapping[str, object], target: str) -> bool:
    steps = flow_payload.get("steps")
    if not isinstance(steps, list):
        return False
    return any(isinstance(step, Mapping) and step.get("target") == target for step in steps)


def _mark_reviewed_argument_errors(target: str | None, lane: str | None) -> list[dict[str, str]]:
    errors: list[dict[str, str]] = []
    if not target:
        errors.append(_error("target", "mark-reviewed requires --target"))
    if not lane:
        errors.append(_error("lane", "mark-reviewed requires --lane"))
    elif lane not in {"uia", "vision", "flow"}:
        errors.append(_error("lane", "invalid lane: expected uia, vision, or flow"))
    return errors


def _read_required(root: Path, relative_path: str) -> tuple[LoadedSource | None, dict[str, str] | None]:
    path = root / relative_path
    if not path.is_file():
        return None, _error(relative_path, f"missing required file: {relative_path}")
    return _try_read_source(root, path)


def _selected_scenarios(
    root: Path,
    scenario: str | None,
    all_scenarios: bool,
) -> tuple[list[LoadedSource], list[dict[str, str]]]:
    if scenario and all_scenarios:
        return [], [_error("scenario", "choose --scenario or --all, not both")]
    if scenario:
        path = Path(scenario)
        path = path if path.is_absolute() else root / path
        if not path.is_file():
            return [], [_error(_relative_name(root, path), "scenario file is missing")]
        source, error = _try_read_source(root, path)
        return ([source] if source is not None else []), ([error] if error is not None else [])
    if not all_scenarios:
        return [], [_error("scenario", "choose --scenario or --all")]
    scenario_root = root / "scenarios"
    paths = sorted(scenario_root.glob("*.yaml")) if scenario_root.is_dir() else []
    if not paths:
        return [], [_error("scenarios", "no scenario YAML files found")]
    sources: list[LoadedSource] = []
    errors: list[dict[str, str]] = []
    for path in paths:
        source, error = _try_read_source(root, path)
        if source is not None:
            sources.append(source)
        if error is not None:
            errors.append(error)
    return sources, errors


def _read_source(root: Path, path: Path) -> LoadedSource:
    return LoadedSource(path=path, relative_path=_relative_name(root, path), text=path.read_text(encoding="utf-8"))


def _try_read_source(root: Path, path: Path) -> tuple[LoadedSource | None, dict[str, str] | None]:
    try:
        return _read_source(root, path), None
    except (OSError, UnicodeDecodeError) as exc:
        return None, _error(_relative_name(root, path), f"failed to read file: {exc}")


def _relative_name(root: Path, path: Path) -> str:
    try:
        return path.relative_to(root).as_posix()
    except ValueError:
        return path.as_posix()


def _expanded_steps(scenario: ScenarioDefinitionV1, flow_set: FlowSet) -> Iterable[object]:
    for step in scenario.steps:
        if step.action == "run_flow" and step.flow in flow_set.flows:
            yield from flow_set.flows[step.flow].steps
        elif step.action != "run_flow":
            yield step


def _default_driver(scenario: ScenarioDefinitionV1, key: str) -> str | None:
    value = scenario.defaults.get(key)
    return value if isinstance(value, str) else None


def _lane_for_driver(locator: LocatorDefinition, driver: str | None) -> LocatorLaneDefinition | None:
    if driver == "uia":
        return locator.uia
    if driver == VISION_DRIVER:
        return locator.vision
    return None


def _has_vision_selector(selectors: Mapping[str, object]) -> bool:
    for key in selectors:
        normalized = str(key).lower()
        if normalized in {"region", "regions", "text"} or "template" in normalized:
            return True
    return False


def _evidence_files(evidence_root: Path) -> list[Path]:
    if not evidence_root.is_dir():
        return []
    root = evidence_root.resolve()
    files: list[Path] = []
    for path in evidence_root.rglob("*"):
        contained = path.parent.resolve(strict=False) / path.name
        if not _is_inside(contained, root):
            continue
        if path.is_file() or path.is_symlink():
            files.append(contained)
    return sorted(files)


def _delete_evidence_files(evidence_root: Path, files: list[Path]) -> tuple[list[Path], list[dict[str, str]]]:
    root = evidence_root.resolve()
    deleted: list[Path] = []
    errors: list[dict[str, str]] = []
    for path in files:
        contained = path.parent.resolve(strict=False) / path.name
        if not _is_inside(contained, root):
            continue
        try:
            if contained.is_file() or contained.is_symlink():
                contained.unlink()
                deleted.append(contained)
        except OSError as exc:
            errors.append(_error(str(contained), f"failed to delete evidence: {exc}"))
    return deleted, errors


def _unsafe_evidence_root_error(evidence_root: Path) -> dict[str, str] | None:
    if not evidence_root.exists() and not evidence_root.is_symlink():
        return None
    is_junction = getattr(evidence_root, "is_junction", lambda: False)
    if evidence_root.is_symlink() or is_junction():
        return _error(str(evidence_root), "evidence root is unsafe to traverse")
    return None


def _remove_empty_dirs(evidence_root: Path) -> None:
    if not evidence_root.is_dir():
        return
    for path in sorted(evidence_root.rglob("*"), reverse=True):
        if path.is_dir():
            try:
                path.rmdir()
            except OSError:
                pass


def _is_inside(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
    except ValueError:
        return False
    return True


def _assess_payload(
    status: str,
    entries: list[dict[str, object]],
    errors: list[dict[str, str]],
) -> dict[str, object]:
    return {
        "command": "assess-uia-coverage",
        "status": status,
        "entries": entries,
        "errors": errors,
    }


def _discover_uia_payload(
    status: str,
    selector: Mapping[str, object] | None,
    candidates: list[object],
    errors: list[dict[str, str]],
) -> dict[str, object]:
    return {
        "command": "discover-uia",
        "status": status,
        "driver": "uia",
        "selector": dict(selector) if selector is not None else None,
        "candidate_count": len(candidates),
        "candidates": candidates,
        "errors": errors,
    }


def _discover_vision_payload(
    status: str,
    window_binding: Mapping[str, object],
    debug_retain_raw: bool,
    candidates: list[object],
    artifacts: list[object],
    errors: list[dict[str, str]],
) -> dict[str, object]:
    return {
        "command": "discover-vision",
        "status": status,
        "driver": "vision",
        "window_binding": dict(window_binding),
        "debug_retain_raw": debug_retain_raw,
        "candidate_count": len(candidates),
        "candidates": candidates,
        "artifacts": artifacts,
        "errors": errors,
    }


def _capture_session_payload(
    status: str,
    pages: Sequence[Mapping[str, object]],
    errors: list[dict[str, str]],
) -> dict[str, object]:
    return {
        "command": "capture-session",
        "status": status,
        "page_count": len(pages),
        "pages": list(pages),
        "errors": errors,
    }


def _mark_reviewed_payload(
    target: str | None,
    lane: str | None,
    reviewer: str | None,
    updated: list[dict[str, str]],
    errors: list[dict[str, str]],
    status: str,
) -> dict[str, object]:
    return {
        "command": "mark-reviewed",
        "status": status,
        "target": target,
        "lane": lane,
        "reviewer": reviewer,
        "updated": updated,
        "errors": errors,
    }


def _doctor_payload(
    target: str | None,
    query: str | None,
    findings: list[dict[str, str]],
    recommendations: list[str],
    errors: list[dict[str, str]],
    status: str,
) -> dict[str, object]:
    return {
        "command": "doctor",
        "status": status,
        "target": target,
        "query": query,
        "findings": findings,
        "recommendations": recommendations,
        "errors": errors,
    }


def _emit_or_write(payload: Mapping[str, object], output: str | None) -> dict[str, str] | None:
    if output is None:
        _emit(payload)
        return None
    path = Path(output)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(_json_text(payload), encoding="utf-8")
    except OSError as exc:
        return _error(str(path), f"failed to write output: {exc}")
    return None


def _emit_or_write_failure(payload: Mapping[str, object], output: str | None, command: str = "assess-uia-coverage") -> None:
    write_error = _emit_or_write(payload, output)
    if write_error is None:
        return
    failed = dict(payload)
    failed["command"] = command
    failed["status"] = "failed"
    failed["errors"] = [write_error]
    _emit(failed)


def _error(path: str, message: str) -> dict[str, str]:
    return {"path": path, "message": message}


def _emit(payload: Mapping[str, object]) -> None:
    print(_json_text(payload))


def _json_text(payload: Mapping[str, object]) -> str:
    return json.dumps(payload, sort_keys=True, indent=2)


if __name__ == "__main__":
    sys.exit(main())
