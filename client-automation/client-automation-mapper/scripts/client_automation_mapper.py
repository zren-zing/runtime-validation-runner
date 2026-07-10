from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Iterable, Mapping, Sequence


if __package__ in {None, ""}:
    repo_root = Path(__file__).resolve().parents[1]
    if str(repo_root) not in sys.path:
        sys.path.insert(0, str(repo_root))

from scripts.client_automation_contracts import (
    API_VERSION,
    FlowSet,
    LocatorSet,
    POINTER_DRIVER,
    ReviewState,
    ScenarioDefinitionV1,
    VISION_DRIVER,
)
from scripts.client_automation_coverage import CoverageEntry
from scripts.client_automation_feedback import load_feedback, map_patch_from_feedback
from scripts.mapper.inference.business import (
    business_inference_status,
    business_review_questions,
    infer_business_candidates,
    infer_business_payload,
)
from scripts.mapper.hygiene.evidence import (
    delete_evidence_files,
    evidence_files,
    is_inside,
    remove_empty_dirs,
    unsafe_evidence_root_error,
)
from scripts.mapper.discovery.uia import (
    candidate_path,
    candidate_selectors,
    candidate_target,
    discover_live_uia_candidates,
    iter_capture_session_samples,
    iter_top_level_uia_windows,
    safe_bool_attr,
    safe_bounds,
    safe_int_attr,
    safe_str_attr,
    safe_visible,
    slug,
    uia_candidate,
    wait_for_uia_window,
    walk_uia_candidates,
    window_matches,
)
from scripts.mapper.discovery.vision import (
    capture_live_visual_sample,
    capture_uia_window_image,
    capture_uia_window_png,
    iter_capture_session_visual_samples,
    native_window_handle,
    window_bounds,
)
from scripts.mapper.capture.session import CaptureSessionConfig, CaptureSessionDeps, run_capture_session
from scripts.mapper.io.files import (
    LoadedSource,
    load_json_object,
    load_yaml_mapping,
    read_required,
    read_source,
    relative_name,
    selected_scenarios,
    try_read_source,
    write_bytes_file,
    write_json_file,
    write_yaml_mapping,
)
from scripts.mapper.validation.contracts import (
    CompiledScenario,
    ci_fallback_errors,
    ci_review_errors,
    contract_result,
    coverage_entries,
    coverage_entry_json,
    default_driver,
    expanded_steps,
    has_vision_selector,
    lane_for_driver,
    load_and_compile_selected,
    load_contracts_and_scenarios,
    load_locator_set,
    vision_lane_errors,
)


PASSING_COVERAGE_STATUSES = frozenset(
    {"covered", "covered-by-vision-fallback", "weak-coverage"}
)
REVIEWED_STATES = frozenset({ReviewState.REVIEWED, ReviewState.CI_APPROVED})
def main(argv: Sequence[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    if args.command == "infer-business":
        return _infer_business_command(args)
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

    infer_business = subparsers.add_parser("infer-business")
    _add_automation_root(infer_business)
    infer_business.add_argument("--fixture", required=True)
    infer_business.add_argument("--output")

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
    capture_session.add_argument("--capture-unchanged", action="store_true")
    capture_session.add_argument("--ready-confirm", action="store_true")
    capture_session.add_argument("--capture-visual", action="store_true")
    capture_session.add_argument("--visual-fixture-dir")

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
    boundary_errors = _artifact_window_binding_errors(artifacts, window_binding)
    privacy_errors.extend(boundary_errors)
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


def _infer_business_command(args: argparse.Namespace) -> int:
    fixture, fixture_error = _load_fixture(Path(args.fixture))
    if fixture_error is not None:
        payload = {
            "command": "infer-business",
            "status": "failed",
            "errors": [fixture_error],
        }
        write_error = _emit_or_write(payload, args.output)
        if write_error is not None:
            _emit({"command": "infer-business", "status": "failed", "errors": [write_error]})
        return 1

    payload = infer_business_payload(fixture or {})
    write_error = _emit_or_write(payload, args.output)
    if write_error is not None:
        _emit({"command": "infer-business", "status": "failed", "errors": [write_error]})
        return 1
    return 0


_infer_business_candidates = infer_business_candidates
_business_inference_status = business_inference_status
_business_review_questions = business_review_questions


def _capture_session_command(args: argparse.Namespace) -> int:
    selector, selector_error = _live_target_selector(args)
    if selector_error is not None:
        _emit(_capture_session_payload("failed", [], [selector_error]))
        return 1

    root = Path(args.automation_root)
    config = CaptureSessionConfig(
        root=root,
        selector=selector,
        window_title=args.window_title,
        timeout_s=args.timeout_s,
        interval_s=args.interval_s,
        max_captures=args.max_captures,
        ready_confirm=args.ready_confirm,
        capture_visual=args.capture_visual,
        visual_fixture_dir=args.visual_fixture_dir,
        capture_unchanged=args.capture_unchanged,
        no_write_locators=args.no_write_locators,
    )
    deps = CaptureSessionDeps(
        load_existing_pages=_load_existing_pages,
        load_capture_decisions=_load_capture_decisions,
        wait_for_capture_ready=_wait_for_capture_ready,
        iter_uia_samples=_iter_capture_session_samples,
        iter_visual_samples=_iter_capture_session_visual_samples,
        fingerprint_candidates=_fingerprint_candidates,
        derive_regions=_derive_capture_regions,
        visual_hash=_visual_hash,
        capture_page_payload=_capture_page_payload,
        write_json_file=_write_json_file,
        write_bytes_file=_write_bytes_file,
        merge_generated_locators=_merge_generated_locators,
        relative_name=_relative_name,
        write_pages_yaml=_write_pages_yaml,
        next_capture_decision=_next_capture_decision,
        report_capture=_report_saved_capture,
        error_factory=_error,
        payload_factory=_capture_session_payload,
        emit=_emit,
    )
    return run_capture_session(config, decisions_path=args.decision_script, deps=deps)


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
            if locator.pointer is not None:
                if locator.vision is None:
                    findings.append({"code": "pointer-missing-vision", "target": target})
                    recommendations.append("add reviewed vision lane for pointer fallback readiness")
                elif locator.vision.review_state not in REVIEWED_STATES:
                    findings.append({"code": "pointer-vision-unreviewed", "target": target})
                    if "review vision fallback" not in recommendations:
                        recommendations.append("review vision fallback")
                if locator.pointer.review_state not in REVIEWED_STATES:
                    findings.append({"code": "pointer-unreviewed", "target": target})
                    recommendations.append("review pointer fallback")

    _emit(_doctor_payload(target, args.query, findings, recommendations, [], "passed"))
    return 0


def _load_and_compile_selected(root: Path, scenario: str | None, all_scenarios: bool) -> dict[str, object]:
    return load_and_compile_selected(root, scenario, all_scenarios, error_factory=_error)


def _load_contracts_and_scenarios(
    root: Path,
    scenario: str | None,
    all_scenarios: bool,
) -> dict[str, object]:
    return load_contracts_and_scenarios(root, scenario, all_scenarios, error_factory=_error)


def _load_locator_set(root: Path) -> tuple[LocatorSet | None, list[dict[str, str]]]:
    return load_locator_set(root, error_factory=_error)


def _contract_result(
    *,
    locator_set: LocatorSet | None = None,
    flow_set: FlowSet | None = None,
    scenarios: list[tuple[LoadedSource, ScenarioDefinitionV1]] | None = None,
    errors: list[dict[str, str]] | None = None,
) -> dict[str, object]:
    return contract_result(locator_set=locator_set, flow_set=flow_set, scenarios=scenarios, errors=errors)


def _ci_review_errors(compiled: list[CompiledScenario]) -> list[dict[str, str]]:
    return ci_review_errors(compiled, error_factory=_error)


def _ci_fallback_errors(
    scenarios: list[tuple[LoadedSource, ScenarioDefinitionV1]],
    flow_set: FlowSet | None,
    locator_set: LocatorSet | None,
) -> list[dict[str, str]]:
    return ci_fallback_errors(scenarios, flow_set, locator_set, error_factory=_error)


def _vision_lane_errors(locator_set: LocatorSet, ci: bool) -> tuple[list[dict[str, str]], int]:
    return vision_lane_errors(locator_set, ci, error_factory=_error)


def _coverage_entries(compiled: list[CompiledScenario], fixture: Mapping[str, object]) -> list[dict[str, object]]:
    return coverage_entries(compiled, fixture)


def _coverage_entry_json(entry: CoverageEntry) -> dict[str, object]:
    return coverage_entry_json(entry)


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
    *,
    ready_confirm: bool = False,
) -> dict[str, object]:
    if decisions is not None:
        if sample_count > len(decisions):
            return {"action": "stop"}
        return decisions[sample_count - 1]

    if ready_confirm:
        return {"action": "save", "pageId": f"capture-{sample_count:03d}"}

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


def _report_saved_capture(
    *,
    page_entry: Mapping[str, object],
    candidates: Sequence[Mapping[str, object]],
    uia_evidence: str,
    visual_evidence: str | None,
) -> None:
    signals = page_entry.get("signals")
    signal_text = ""
    if isinstance(signals, Mapping):
        signal_text = (
            " | "
            f"uiaChanged={bool(signals.get('uiaChanged'))} "
            f"visualChanged={bool(signals.get('visualChanged'))} "
            f"userReady={bool(signals.get('userReady'))}"
        )
    print(
        f"Saved capture {page_entry.get('pageId')} | "
        f"candidates: {len(candidates)}{signal_text}",
        file=sys.stderr,
    )
    print(f"  fingerprint: {page_entry.get('fingerprint')}", file=sys.stderr)
    print(f"  UIA evidence: {uia_evidence}", file=sys.stderr)
    if visual_evidence is not None:
        print(f"  visual evidence: {visual_evidence}", file=sys.stderr)
    review_summary = _human_capture_review_summary(candidates)
    print("  Human review summary:", file=sys.stderr)
    print(f"    likely module/state: {review_summary['module']}", file=sys.stderr)
    print(f"    review focus: {review_summary['focus']}", file=sys.stderr)
    print(f"    captured entries: {review_summary['entries']}", file=sys.stderr)
    regions = page_entry.get("regions")
    if isinstance(regions, Sequence) and not isinstance(regions, (str, bytes)):
        region_lines = _capture_region_summary_lines(regions)
        if region_lines:
            print("  Regions:", file=sys.stderr)
            for line in region_lines:
                print(f"    {line}", file=sys.stderr)
    preview_count = min(8, len(candidates))
    if preview_count:
        print(f"  UIA candidates preview ({preview_count}/{len(candidates)}):", file=sys.stderr)
    for candidate in candidates[:preview_count]:
        print(
            "  - "
            + str(candidate.get("target", ""))
            + " | "
            + str(candidate.get("automationId", ""))
            + " | "
            + str(candidate.get("name", ""))
            + " | "
            + str(candidate.get("controlType", "")),
            file=sys.stderr,
        )


def _human_capture_review_summary(candidates: Sequence[Mapping[str, object]]) -> dict[str, str]:
    counts = {
        "inputs": 0,
        "buttons": 0,
        "menus": 0,
        "lists": 0,
        "tables": 0,
        "tabs": 0,
        "security": 0,
    }
    entry_names: list[str] = []
    for candidate in candidates:
        control_type = str(candidate.get("controlType") or "")
        target = str(candidate.get("target") or "")
        automation_id = str(candidate.get("automationId") or "")
        name = str(candidate.get("name") or "")
        combined = f"{target} {automation_id} {name}".lower()
        if control_type == "EditControl":
            counts["inputs"] += 1
        if control_type in {"ButtonControl", "SplitButtonControl", "HyperlinkControl"}:
            counts["buttons"] += 1
        if "menu" in combined or control_type in {"MenuControl", "MenuItemControl"}:
            counts["menus"] += 1
        if "list" in combined or "tree" in combined or control_type in {"ListControl", "TreeControl", "TreeItemControl"}:
            counts["lists"] += 1
        if control_type in {"TableControl", "DataGridControl"}:
            counts["tables"] += 1
        if control_type in {"TabControl", "TabItemControl"}:
            counts["tabs"] += 1
        if any(token in combined for token in ("captcha", "verify", "verification", "password")):
            counts["security"] += 1
        readable_name = name or _readable_identifier(automation_id) or _readable_identifier(target)
        if readable_name and readable_name not in entry_names:
            entry_names.append(readable_name)

    module = _capture_state_hint(counts)
    focus = ", ".join(f"{label}={count}" for label, count in counts.items() if count)
    if not focus:
        focus = f"structural elements={len(candidates)}"
    entries = ", ".join(entry_names[:8]) if entry_names else "no named entries; inspect raw UIA candidates"
    if len(entry_names) > 8:
        entries += f", +{len(entry_names) - 8} more"
    return {"module": module, "focus": focus, "entries": entries}


def _capture_state_hint(counts: Mapping[str, int]) -> str:
    if counts.get("inputs", 0) and counts.get("buttons", 0):
        return "form-like state"
    if counts.get("tabs", 0) and (counts.get("tables", 0) or counts.get("lists", 0)):
        return "tabbed data state"
    if counts.get("lists", 0) or counts.get("menus", 0):
        return "navigation or selection state"
    if counts.get("tables", 0):
        return "data-heavy state"
    return "unknown; review candidate names and evidence"


CONTAINER_REGION_CONTROLS = frozenset(
    {
        "WindowControl",
        "PaneControl",
        "GroupControl",
        "TabControl",
        "TreeControl",
        "ListControl",
        "TableControl",
        "DataGridControl",
        "MenuControl",
        "ToolBarControl",
    }
)


def _derive_capture_regions(candidates: Sequence[Mapping[str, object]]) -> list[dict[str, object]]:
    indexed = [
        (candidate, _candidate_path_parts(candidate))
        for candidate in candidates
    ]
    regions: list[dict[str, object]] = []
    for candidate, path_parts in indexed:
        if not path_parts or not _is_region_container(candidate):
            continue
        region_candidates = [
            nested
            for nested, nested_path in indexed
            if _path_has_prefix(nested_path, path_parts)
        ]
        if len(region_candidates) <= 1:
            continue
        regions.append(_capture_region(candidate, path_parts, region_candidates))
    return _nest_capture_regions(regions)


def _capture_region(
    candidate: Mapping[str, object],
    path_parts: Sequence[str],
    region_candidates: Sequence[Mapping[str, object]],
) -> dict[str, object]:
    label = _region_label(candidate)
    region = {
        "regionId": _slug(str(candidate.get("target") or path_parts[-1] or label)),
        "label": label,
        "role": _region_role(candidate),
        "path": list(path_parts),
        "candidateCount": len(region_candidates),
        "fingerprint": _fingerprint_candidates(region_candidates),
        "targets": [
            str(nested.get("target"))
            for nested in region_candidates
            if nested.get("target")
        ],
        "children": [],
    }
    bounds = _region_bounds(candidate.get("bounds"))
    if bounds is not None:
        region["bounds"] = bounds
    return region


def _nest_capture_regions(regions: Sequence[dict[str, object]]) -> list[dict[str, object]]:
    by_path = {
        tuple(region["path"]): dict(region, children=[])
        for region in sorted(regions, key=lambda item: len(item["path"]))
        if isinstance(region.get("path"), list)
    }
    roots: list[dict[str, object]] = []
    for path, region in by_path.items():
        parent = _nearest_region_parent(path, by_path)
        if parent is None:
            roots.append(region)
        else:
            parent["children"].append(region)
    return roots


def _nearest_region_parent(
    path: tuple[object, ...],
    by_path: Mapping[tuple[object, ...], dict[str, object]],
) -> dict[str, object] | None:
    for index in range(len(path) - 1, 0, -1):
        parent = by_path.get(path[:index])
        if parent is not None:
            return parent
    return None


def _capture_region_summary_lines(regions: Sequence[object], *, indent: int = 0) -> list[str]:
    lines: list[str] = []
    for region in regions:
        if not isinstance(region, Mapping):
            continue
        prefix = "  " * indent
        role = str(region.get("role") or "region")
        label = str(region.get("label") or region.get("regionId") or "unnamed")
        count = int(region.get("candidateCount") or 0)
        lines.append(f"{prefix}- {role}: {label} ({count} candidates)")
        children = region.get("children")
        if isinstance(children, Sequence) and not isinstance(children, (str, bytes)):
            lines.extend(_capture_region_summary_lines(children, indent=indent + 1))
    return lines


def _is_region_container(candidate: Mapping[str, object]) -> bool:
    control_type = str(candidate.get("controlType") or "")
    if control_type == "WindowControl" and _candidate_depth(candidate) == 0:
        return False
    return control_type in CONTAINER_REGION_CONTROLS


def _candidate_depth(candidate: Mapping[str, object]) -> int | None:
    depth = candidate.get("depth")
    if isinstance(depth, int):
        return depth
    try:
        return int(str(depth))
    except (TypeError, ValueError):
        return None


def _candidate_path_parts(candidate: Mapping[str, object]) -> list[str]:
    path = candidate.get("path")
    if isinstance(path, str):
        return [part for part in path.split("/") if part]
    if isinstance(path, Sequence) and not isinstance(path, (str, bytes)):
        return [str(part) for part in path if str(part)]
    return []


def _region_bounds(bounds: object) -> dict[str, int] | None:
    if not isinstance(bounds, Mapping):
        return None
    live_shape = _bounds_values(bounds, ("x", "y", "width", "height"))
    if live_shape is not None:
        x, y, width, height = live_shape
        return {"x": x, "y": y, "width": width, "height": height}
    edge_shape = _bounds_values(bounds, ("left", "top", "right", "bottom"))
    if edge_shape is None:
        return None
    left, top, right, bottom = edge_shape
    return {"x": left, "y": top, "width": max(0, right - left), "height": max(0, bottom - top)}


def _bounds_values(bounds: Mapping[str, object], keys: Sequence[str]) -> tuple[int, ...] | None:
    values: list[int] = []
    for key in keys:
        value = bounds.get(key)
        if isinstance(value, bool):
            return None
        if isinstance(value, int):
            values.append(value)
            continue
        try:
            values.append(int(str(value)))
        except (TypeError, ValueError):
            return None
    return tuple(values)


def _path_has_prefix(path: Sequence[str], prefix: Sequence[str]) -> bool:
    return len(path) >= len(prefix) and list(path[: len(prefix)]) == list(prefix)


def _region_label(candidate: Mapping[str, object]) -> str:
    return (
        str(candidate.get("name") or "")
        or _readable_identifier(str(candidate.get("automationId") or ""))
        or _readable_identifier(str(candidate.get("target") or ""))
        or "unnamed region"
    )


def _region_role(candidate: Mapping[str, object]) -> str:
    combined = " ".join(
        [
            str(candidate.get("target") or ""),
            str(candidate.get("automationId") or ""),
            str(candidate.get("name") or ""),
            str(candidate.get("controlType") or ""),
        ]
    ).lower()
    control_type = str(candidate.get("controlType") or "")
    if "dialog" in combined or "modal" in combined or "popup" in combined:
        return "dialog"
    if "topbar" in combined or "toolbar" in combined or control_type == "ToolBarControl":
        return "topbar"
    if "sidebar" in combined or "sidemenu" in combined or "nav" in combined or control_type == "TreeControl":
        return "navigation"
    if "detail" in combined or "drawer" in combined or "right-panel" in combined:
        return "detail-panel"
    if "tab" in combined or control_type == "TabControl":
        return "tab"
    if control_type in {"TableControl", "DataGridControl", "ListControl"} or any(
        token in combined for token in ("table", "grid", "list")
    ):
        return "data-region"
    if "main" in combined or "content" in combined or "workspace" in combined:
        return "content"
    return "region"


def _readable_identifier(value: str) -> str:
    cleaned = value.replace("_", " ").replace("-", " ").replace(".", " ")
    parts = [part for part in cleaned.split() if part and not part.lower().startswith("qmltype")]
    return " ".join(parts[:6])


def _wait_for_capture_ready() -> None:
    if sys.stdin.isatty():
        input("Press Enter after the UI is ready to capture...")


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


def _visual_hash(visual_bytes: bytes) -> str:
    return f"sha256:{hashlib.sha256(visual_bytes).hexdigest()}"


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


def _artifact_window_binding_errors(
    artifacts: list[object],
    window_binding: Mapping[str, object],
) -> list[dict[str, str]]:
    active_binding_id = window_binding.get("bindingId")
    if not isinstance(active_binding_id, str) or not active_binding_id:
        return []
    errors: list[dict[str, str]] = []
    for index, artifact in enumerate(artifacts):
        if not isinstance(artifact, Mapping):
            continue
        path = f"artifacts[{index}]"
        binding_id = artifact.get("windowBindingId")
        if binding_id is None:
            errors.append(_error(path, "target-window artifact is missing windowBindingId"))
        elif binding_id != active_binding_id:
            errors.append(_error(path, "target-window artifact windowBindingId mismatch"))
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
    return load_json_object(path, label, error_factory=_error)


def _load_yaml_mapping(path: Path, label: str) -> tuple[dict[str, object], dict[str, str] | None]:
    return load_yaml_mapping(path, label, error_factory=_error)


def _write_yaml_mapping(path: Path, payload: Mapping[str, object]) -> dict[str, str] | None:
    return write_yaml_mapping(path, payload, error_factory=_error)


def _write_json_file(path: Path, payload: Mapping[str, object]) -> dict[str, str] | None:
    return write_json_file(path, payload, error_factory=_error, json_text_factory=_json_text)


def _write_bytes_file(path: Path, payload: bytes) -> dict[str, str] | None:
    return write_bytes_file(path, payload, error_factory=_error)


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
    elif lane not in {"uia", "vision", "pointer", "flow"}:
        errors.append(_error("lane", "invalid lane: expected uia, vision, pointer, or flow"))
    return errors


def _read_required(root: Path, relative_path: str) -> tuple[LoadedSource | None, dict[str, str] | None]:
    return read_required(root, relative_path, error_factory=_error)


def _selected_scenarios(
    root: Path,
    scenario: str | None,
    all_scenarios: bool,
) -> tuple[list[LoadedSource], list[dict[str, str]]]:
    return selected_scenarios(root, scenario, all_scenarios, error_factory=_error)


def _read_source(root: Path, path: Path) -> LoadedSource:
    return read_source(root, path)


def _try_read_source(root: Path, path: Path) -> tuple[LoadedSource | None, dict[str, str] | None]:
    return try_read_source(root, path, error_factory=_error)


def _relative_name(root: Path, path: Path) -> str:
    return relative_name(root, path)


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
    if driver == POINTER_DRIVER:
        return locator.pointer
    return None


def _has_vision_selector(selectors: Mapping[str, object]) -> bool:
    for key in selectors:
        normalized = str(key).lower()
        if normalized in {"region", "regions", "text"} or "template" in normalized:
            return True
    return False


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


_discover_live_uia_candidates = discover_live_uia_candidates
_wait_for_uia_window = wait_for_uia_window
_iter_top_level_uia_windows = iter_top_level_uia_windows
_window_matches = window_matches
_walk_uia_candidates = walk_uia_candidates
_uia_candidate = uia_candidate
_candidate_path = candidate_path
_candidate_target = candidate_target
_candidate_selectors = candidate_selectors
_slug = slug
_safe_str_attr = safe_str_attr
_safe_int_attr = safe_int_attr
_safe_bool_attr = safe_bool_attr
_safe_bounds = safe_bounds
_safe_visible = safe_visible
_capture_live_visual_sample = capture_live_visual_sample
_capture_uia_window_png = capture_uia_window_png
_capture_uia_window_image = capture_uia_window_image
_native_window_handle = native_window_handle
_window_bounds = window_bounds
_evidence_files = evidence_files
_delete_evidence_files = lambda evidence_root, files: delete_evidence_files(
    evidence_root,
    files,
    error_factory=_error,
)
_unsafe_evidence_root_error = lambda evidence_root: unsafe_evidence_root_error(
    evidence_root,
    error_factory=_error,
)
_remove_empty_dirs = remove_empty_dirs
_is_inside = is_inside


def _iter_capture_session_visual_samples(
    *,
    selector: Mapping[str, object] | None,
    window_title: str | None,
    timeout_s: float,
    interval_s: float,
    max_captures: int,
    visual_fixture_dir: str | None = None,
) -> Iterable[bytes]:
    import time

    if visual_fixture_dir is not None:
        yield from iter_capture_session_visual_samples(
            selector=selector,
            window_title=window_title,
            timeout_s=timeout_s,
            interval_s=interval_s,
            max_captures=max_captures,
            visual_fixture_dir=visual_fixture_dir,
        )
        return

    capture_count = 0
    while max_captures <= 0 or capture_count < max_captures:
        capture_count += 1
        yield _capture_live_visual_sample(
            selector=selector,
            window_title=window_title,
            timeout_s=timeout_s,
        )
        if max_captures > 0 and capture_count >= max_captures:
            break
        time.sleep(max(0.1, float(interval_s)))


if __name__ == "__main__":
    sys.exit(main())
