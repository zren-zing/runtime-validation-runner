from __future__ import annotations

import hashlib
import json
import re
from copy import deepcopy
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml

from rvr_v3.loader import LoadError, load_locators, load_scenario
from rvr_v3.trace import API_VERSION


class ReviewError(ValueError):
    def __init__(self, message: str, *, status: int = 1):
        super().__init__(message)
        self.status = status


def promote_review(
    *,
    automation_root: str | Path,
    scenario: str | Path,
    locators: str | Path,
    safety_report: str | Path,
    trace: str | Path,
    uniqueness_proof: str | Path,
    reviewed_at: str | None = None,
) -> dict[str, Any]:
    scenario_doc = load_scenario(automation_root, scenario)
    locator_doc = load_locators(automation_root, locators)
    safety_path = _resolve_path_under_root(automation_root, safety_report, must_exist=True)
    trace_path = _resolve_path_under_root(automation_root, trace, must_exist=True)
    proof_path = _resolve_path_under_root(automation_root, uniqueness_proof, must_exist=True)

    safety_doc = _load_json_mapping(safety_path, safety_report)
    trace_doc = _load_json_mapping(trace_path, trace)
    proof_doc = _load_json_mapping(proof_path, uniqueness_proof)

    _reject_manual_review_without_stamp(scenario_doc.raw)
    _validate_trace(trace_doc)

    scenario_hash = _canonical_digest(_scenario_hash_payload(scenario_doc.raw))
    locator_hash = _canonical_digest(locator_doc.raw)
    trace_hash = _sha256_file(trace_path)
    _validate_safety_report(
        safety_doc,
        trace_hash=trace_hash,
        scenario_hash=scenario_hash,
        locator_hash=locator_hash,
    )
    proof_mode = _validate_uniqueness_proof(
        proof_doc,
        scenario_hash=scenario_hash,
        locator_hash=locator_hash,
        required_targets=_scenario_targets(scenario_doc.raw),
        locator_targets=set(_locator_targets(locator_doc.raw)),
    )
    if str(trace_doc.get("proofMode", "")) != proof_mode:
        raise ReviewError("Trace proofMode does not match uniqueness proof", status=2)

    reviewer = str(safety_doc.get("reviewer", ""))
    timestamp = reviewed_at or _utc_timestamp()
    reviewed_scenario, reviewed_locators, stamp = _promoted_documents(
        scenario_doc.raw,
        locator_doc.raw,
        trace_hash=trace_hash,
        reviewer=reviewer,
        reviewed_at=timestamp,
        proof_mode=proof_mode,
    )

    _validate_promoted_documents(reviewed_scenario, reviewed_locators)
    _write_reviewed_documents(
        scenario_doc.path,
        reviewed_scenario,
        locator_doc.path,
        reviewed_locators,
    )

    return {
        "scenarioPath": str(scenario_doc.path),
        "locatorPath": str(locator_doc.path),
        "reviewer": reviewer,
        "reviewedAt": timestamp,
        "proofMode": proof_mode,
        "releaseReady": proof_mode == "live",
        "traceHash": trace_hash,
        "scenarioHash": stamp["scenarioHash"],
        "locatorHash": stamp["locatorHash"],
    }


def _validate_safety_report(
    report: dict[str, Any],
    *,
    trace_hash: str,
    scenario_hash: str,
    locator_hash: str,
) -> None:
    _validate_header(report, kind="SafetyReviewReport", label="safety report")
    if report.get("status") != "passed":
        raise ReviewError(f"Safety report must have passed status: {report.get('status')}", status=2)
    if report.get("reviewer") != "safety-reviewer":
        raise ReviewError("Safety report reviewer must be safety-reviewer", status=2)
    blocking_findings = report.get("blockingFindings")
    if not isinstance(blocking_findings, list):
        raise ReviewError("Safety report blockingFindings must be a list", status=2)
    if blocking_findings:
        raise ReviewError("Safety report has blocking findings", status=2)
    _require_hash(report, "traceHash", trace_hash, "Safety report traceHash")
    _require_hash(report, "scenarioHash", scenario_hash, "Safety report scenarioHash")
    _require_hash(report, "locatorHash", locator_hash, "Safety report locatorHash")


def _validate_trace(trace: dict[str, Any]) -> None:
    _validate_header(trace, kind="ActionTrace", label="trace")
    if trace.get("status") != "passed":
        raise ReviewError(f"Trace must have passed status: {trace.get('status')}", status=2)
    proof_mode = trace.get("proofMode")
    if proof_mode not in {"fixture", "live"}:
        raise ReviewError(f"Trace proofMode must be fixture or live: {proof_mode}", status=2)
    if not isinstance(trace.get("entries"), list):
        raise ReviewError("Trace entries must be a list", status=2)


def _validate_uniqueness_proof(
    proof: dict[str, Any],
    *,
    scenario_hash: str,
    locator_hash: str,
    required_targets: set[str],
    locator_targets: set[str],
) -> str:
    _validate_header(proof, kind="UniquenessProof", label="uniqueness proof")
    if proof.get("status") != "passed":
        raise ReviewError(f"Uniqueness proof must have passed status: {proof.get('status')}", status=2)
    proof_mode = proof.get("proofMode")
    if proof_mode not in {"fixture", "live"}:
        raise ReviewError(f"Uniqueness proof proofMode must be fixture or live: {proof_mode}", status=2)
    _require_hash(proof, "scenarioHash", scenario_hash, "Uniqueness proof scenarioHash")
    _require_hash(proof, "locatorHash", locator_hash, "Uniqueness proof locatorHash")
    fixture_hash = proof.get("fixtureHash")
    if not isinstance(fixture_hash, str) or not re.fullmatch(r"sha256:[0-9a-f]{64}", fixture_hash):
        raise ReviewError("Uniqueness proof fixtureHash must be a sha256 digest", status=2)
    targets = proof.get("targets")
    if not isinstance(targets, list) or not targets:
        raise ReviewError("Uniqueness proof targets must be a non-empty list", status=2)
    proof_targets: set[str] = set()
    for item in targets:
        if not isinstance(item, dict):
            raise ReviewError("Uniqueness proof targets must be mappings", status=2)
        target = item.get("target")
        if not isinstance(target, str) or not target:
            raise ReviewError("Uniqueness proof target must be non-empty", status=2)
        proof_targets.add(target)
        if item.get("candidateCount") != 1:
            raise ReviewError(f"Uniqueness proof target {target} is not unique", status=2)
    missing_targets = required_targets - proof_targets
    if missing_targets:
        missing = ", ".join(sorted(missing_targets))
        raise ReviewError(f"Uniqueness proof missing scenario targets: {missing}", status=2)
    unknown_targets = proof_targets - locator_targets
    if unknown_targets:
        unknown = ", ".join(sorted(unknown_targets))
        raise ReviewError(f"Uniqueness proof targets are not defined in locators: {unknown}", status=2)
    return str(proof_mode)


def _validate_header(document: dict[str, Any], *, kind: str, label: str) -> None:
    if document.get("apiVersion") != API_VERSION:
        raise ReviewError(f"Invalid {label} apiVersion: {document.get('apiVersion')}", status=2)
    if document.get("kind") != kind:
        raise ReviewError(f"Invalid {label} kind: {document.get('kind')}", status=2)


def _require_hash(document: dict[str, Any], key: str, expected: str, label: str) -> None:
    actual = document.get(key)
    if actual != expected:
        raise ReviewError(f"{label} does not match current artifact", status=2)


def _reject_manual_review_without_stamp(scenario: dict[str, Any]) -> None:
    review = _mapping(_mapping(scenario.get("metadata")).get("review"))
    if review.get("state") == "reviewed" and not isinstance(review.get("reviewStamp"), dict):
        raise ReviewError("Reviewed scenario requires reviewStamp from review command", status=2)


def _promoted_documents(
    scenario: dict[str, Any],
    locators: dict[str, Any],
    *,
    trace_hash: str,
    reviewer: str,
    reviewed_at: str,
    proof_mode: str,
) -> tuple[dict[str, Any], dict[str, Any], dict[str, str]]:
    reviewed_locators = _promote_locators(
        locators,
        trace_hash=trace_hash,
        reviewer=reviewer,
        reviewed_at=reviewed_at,
    )
    locator_hash = _canonical_digest(reviewed_locators)
    reviewed_scenario = _promote_scenario(
        scenario,
        trace_hash=trace_hash,
        scenario_hash="",
        locator_hash=locator_hash,
        reviewer=reviewer,
        reviewed_at=reviewed_at,
        proof_mode=proof_mode,
    )

    previous_hash = ""
    for _ in range(10):
        scenario_hash = _canonical_digest(_scenario_hash_payload(reviewed_scenario))
        if scenario_hash == previous_hash:
            return reviewed_scenario, reviewed_locators, {
                "traceHash": trace_hash,
                "scenarioHash": scenario_hash,
                "locatorHash": locator_hash,
            }
        previous_hash = scenario_hash
        reviewed_scenario = _promote_scenario(
            reviewed_scenario,
            trace_hash=trace_hash,
            scenario_hash=scenario_hash,
            locator_hash=locator_hash,
            reviewer=reviewer,
            reviewed_at=reviewed_at,
            proof_mode=proof_mode,
        )

    raise ReviewError("Could not stabilize review stamp hash", status=1)


def _promote_scenario(
    scenario: dict[str, Any],
    *,
    trace_hash: str,
    scenario_hash: str,
    locator_hash: str,
    reviewer: str,
    reviewed_at: str,
    proof_mode: str,
) -> dict[str, Any]:
    promoted = deepcopy(scenario)
    metadata = _ensure_mapping(promoted, "metadata")
    metadata["proofMode"] = proof_mode
    metadata["releaseReady"] = proof_mode == "live"
    metadata["review"] = {
        "state": "reviewed",
        "reviewer": reviewer,
        "reviewStamp": {
            "reviewedAt": reviewed_at,
            "traceHash": trace_hash,
            "scenarioHash": scenario_hash,
            "locatorHash": locator_hash,
            "proofMode": proof_mode,
        },
    }
    return promoted


def _promote_locators(
    locators: dict[str, Any],
    *,
    trace_hash: str,
    reviewer: str,
    reviewed_at: str,
) -> dict[str, Any]:
    promoted = deepcopy(locators)
    locator_map = promoted.get("locators")
    if not isinstance(locator_map, dict) or not locator_map:
        raise ReviewError("Expected locators mapping", status=2)
    for target, locator in locator_map.items():
        if not isinstance(locator, dict):
            raise ReviewError(f"Expected locator {target} mapping", status=2)
        bridge = _ensure_mapping(locator, "bridge")
        bridge["review"] = {
            "state": "reviewed",
            "reviewer": reviewer,
            "reviewStamp": {
                "reviewedAt": reviewed_at,
                "traceHash": trace_hash,
            },
        }
    return promoted


def _locator_targets(locators: dict[str, Any]) -> list[str]:
    locator_map = locators.get("locators")
    if not isinstance(locator_map, dict) or not locator_map:
        raise ReviewError("Expected locators mapping", status=2)
    return [str(target) for target in locator_map]


def _scenario_targets(scenario: dict[str, Any]) -> set[str]:
    targets: set[str] = set()
    for step in [*_sequence(scenario.get("steps")), *_sequence(scenario.get("cleanup"))]:
        if isinstance(step, dict):
            _collect_condition_target(targets, step)
            when_false = step.get("whenFalse")
            if isinstance(when_false, dict):
                _collect_condition_target(targets, when_false)
            for key in ("postcondition", "postCleanupAssertion", "assertion"):
                condition = step.get(key)
                if isinstance(condition, dict):
                    _collect_condition_target(targets, condition)
    for key in ("finalStateAssertions", "assertions"):
        for assertion in _sequence(scenario.get(key)):
            if isinstance(assertion, dict):
                _collect_condition_target(targets, assertion)
    return targets


def _collect_condition_target(targets: set[str], mapping: dict[str, Any]) -> None:
    target = mapping.get("target")
    if isinstance(target, str) and target:
        targets.add(target)


def _write_reviewed_documents(
    scenario_path: Path,
    scenario: dict[str, Any],
    locator_path: Path,
    locators: dict[str, Any],
) -> None:
    original_scenario = scenario_path.read_bytes()
    original_locators = locator_path.read_bytes()
    scenario_text = _yaml_text(scenario)
    locator_text = _yaml_text(locators)

    _atomic_write_text(scenario_path, scenario_text)
    try:
        _atomic_write_text(locator_path, locator_text)
    except Exception:
        _atomic_write_bytes(scenario_path, original_scenario)
        _atomic_write_bytes(locator_path, original_locators)
        raise


def _validate_promoted_documents(scenario: dict[str, Any], locators: dict[str, Any]) -> None:
    review = _mapping(_mapping(scenario.get("metadata")).get("review"))
    stamp = _mapping(review.get("reviewStamp"))
    if stamp.get("scenarioHash") != _canonical_digest(_scenario_hash_payload(scenario)):
        raise ReviewError("Promoted scenario review stamp does not match current scenario", status=1)
    if stamp.get("locatorHash") != _canonical_digest(locators):
        raise ReviewError("Promoted scenario review stamp does not match current locators", status=1)


def _resolve_path_under_root(
    automation_root: str | Path,
    path: str | Path,
    *,
    must_exist: bool,
) -> Path:
    root = Path(automation_root).resolve()
    requested = Path(path)
    target = requested.resolve() if requested.is_absolute() else (root / requested).resolve()
    if not target.is_relative_to(root):
        raise LoadError(f"Path escapes automation root: {requested.as_posix()}")
    if must_exist and not target.is_file():
        raise LoadError(f"File not found: {requested.as_posix()}")
    return target


def _load_json_mapping(path: Path, display_path: str | Path) -> dict[str, Any]:
    try:
        loaded = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=_reject_duplicate_json_keys)
    except ValueError as error:
        if str(error).startswith("Duplicate key:"):
            raise LoadError(f"Duplicate key in file: {Path(display_path).as_posix()}") from error
        raise LoadError(f"Could not parse file: {Path(display_path).as_posix()}") from error
    if not isinstance(loaded, dict):
        raise LoadError(f"Expected mapping document: {Path(display_path).as_posix()}")
    return loaded


def _load_yaml_mapping(path: Path, display_path: str | Path) -> dict[str, Any]:
    try:
        loaded = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as error:
        raise LoadError(f"Could not parse file: {Path(display_path).as_posix()}") from error
    if not isinstance(loaded, dict):
        raise LoadError(f"Expected mapping document: {Path(display_path).as_posix()}")
    return loaded


def _reject_duplicate_json_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    loaded: dict[str, Any] = {}
    for key, value in pairs:
        if key in loaded:
            raise ValueError(f"Duplicate key: {key}")
        loaded[key] = value
    return loaded


def _write_yaml(path: Path, payload: dict[str, Any]) -> None:
    _atomic_write_text(path, _yaml_text(payload))


def _yaml_text(payload: dict[str, Any]) -> str:
    return yaml.safe_dump(payload, sort_keys=False)


def _atomic_write_text(path: Path, content: str) -> None:
    _atomic_write_bytes(path, content.encode("utf-8"))


def _atomic_write_bytes(path: Path, content: bytes) -> None:
    temp = path.with_name(f".{path.name}.tmp")
    temp.write_bytes(content)
    temp.replace(path)


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    return f"sha256:{digest}"


def _canonical_digest(value: Any) -> str:
    canonical = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return f"sha256:{hashlib.sha256(canonical.encode('utf-8')).hexdigest()}"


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


def _ensure_mapping(container: dict[str, Any], key: str) -> dict[str, Any]:
    value = container.get(key)
    if isinstance(value, dict):
        return value
    replacement: dict[str, Any] = {}
    container[key] = replacement
    return replacement


def _mapping(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _sequence(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _utc_timestamp() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")
