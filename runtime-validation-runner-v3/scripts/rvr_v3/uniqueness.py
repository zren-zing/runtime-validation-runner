from __future__ import annotations

import json
import hashlib
import uuid
from copy import deepcopy
from pathlib import Path
from typing import Any

from rvr_v3.loader import LoadError, load_locators, load_scenario
from rvr_v3.review import _canonical_digest, _scenario_hash_payload, _scenario_targets
from rvr_v3.trace import API_VERSION
from rvr_v3.test_data import GeneratedDataError, create_generated_test_data, expand_test_data_templates


_BRIDGE_POLICY_KEYS = {"review", "sensitive"}


class UniquenessProofError(ValueError):
    def __init__(self, message: str, *, status: int = 2):
        super().__init__(message)
        self.status = status


def prove_locators(
    *,
    automation_root: str | Path,
    scenario: str | Path,
    locators: str | Path,
    fixture: str | Path,
    output_dir: str | Path,
    proof_mode: str = "fixture",
) -> dict[str, object]:
    if proof_mode != "fixture":
        raise UniquenessProofError("prove-locators supports only fixture proof mode", status=2)

    scenario_doc = load_scenario(automation_root, scenario)
    locator_doc = load_locators(automation_root, locators)
    try:
        generated_test_data = create_generated_test_data(scenario_doc.raw, execution_id=uuid.uuid4().hex)
        execution_locators = expand_test_data_templates(locator_doc.raw, generated_test_data)
    except GeneratedDataError as error:
        raise UniquenessProofError(str(error), status=2) from error
    fixture_path = _resolve_path_under_root(automation_root, fixture, must_exist=True)
    fixture_doc = _normalize_fixture(
        expand_test_data_templates(_load_json_mapping(fixture_path, fixture), generated_test_data)
    )
    proof_path = _resolve_path_under_root(automation_root, output_dir, must_exist=False) / "uniqueness-proof.json"

    targets: list[dict[str, object]] = []
    for target in sorted(_scenario_targets(scenario_doc.raw)):
        locator = _locator_for_target(execution_locators, target)
        candidate_count = _candidate_count(fixture_doc, locator)
        if candidate_count == 0:
            raise UniquenessProofError(f"Scenario target {target} not found in fixture", status=2)
        if candidate_count != 1:
            raise UniquenessProofError(
                f"Scenario target {target} is not unique: {candidate_count} candidates",
                status=2,
            )
        targets.append({"target": target, "candidateCount": candidate_count})

    if not targets:
        raise UniquenessProofError("Scenario does not reference any locator targets", status=2)

    proof = {
        "apiVersion": API_VERSION,
        "kind": "UniquenessProof",
        "status": "passed",
        "proofMode": "fixture",
        "scenarioHash": _canonical_digest(_scenario_hash_payload(scenario_doc.raw)),
        "locatorHash": _canonical_digest(locator_doc.raw),
        "fixtureHash": _sha256_file(fixture_path),
        "targets": targets,
    }
    _write_json(proof_path, proof)
    return {"proofPath": str(proof_path)}


def _locator_for_target(locators: dict[str, Any], target: str) -> dict[str, Any]:
    locator_map = locators.get("locators")
    if not isinstance(locator_map, dict):
        raise UniquenessProofError("Expected locators mapping", status=2)
    locator_entry = locator_map.get(target)
    if not isinstance(locator_entry, dict):
        raise UniquenessProofError(f"Target {target} is not defined in locators", status=2)
    bridge = locator_entry.get("bridge")
    if not isinstance(bridge, dict) or not bridge:
        raise UniquenessProofError(f"Target {target} does not define bridge locator", status=2)
    return {str(key): value for key, value in bridge.items() if str(key) not in _BRIDGE_POLICY_KEYS}


def _candidate_count(fixture: dict[str, Any], locator: dict[str, Any]) -> int:
    current_page = _current_page(fixture)
    return sum(
        1
        for target in _sequence(fixture.get("targets"))
        if isinstance(target, dict)
        and target.get("visible", True) is True
        and _target_matches(target, locator, current_page)
    )


def _target_matches(target: dict[str, Any], locator: dict[str, Any], current_page: str) -> bool:
    if current_page and target.get("page") != current_page:
        return False
    if "page" in locator and locator.get("page") != target.get("page"):
        return False
    for key, value in locator.items():
        if key == "page":
            continue
        if target.get(key) != value:
            return False
    return True


def _current_page(fixture: dict[str, Any]) -> str:
    state = _mapping(fixture.get("state"))
    for key in ("currentPage", "page"):
        value = state.get(key)
        if isinstance(value, str) and value:
            return value
    value = fixture.get("page")
    return value if isinstance(value, str) else ""


def _normalize_fixture(fixture: dict[str, Any]) -> dict[str, Any]:
    normalized = deepcopy(fixture)
    if isinstance(normalized.get("targets"), list):
        return normalized

    tree = normalized.get("tree")
    if isinstance(tree, dict) and isinstance(tree.get("elements"), list):
        normalized["targets"] = deepcopy(tree["elements"])
        page = tree.get("page")
        if isinstance(page, str) and page and "page" not in normalized:
            normalized["page"] = page
    return normalized


def _load_json_mapping(path: Path, display_path: str | Path) -> dict[str, Any]:
    try:
        loaded = json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=_reject_duplicate_json_keys)
    except json.JSONDecodeError as error:
        raise LoadError(f"Could not parse file: {Path(display_path).as_posix()}") from error
    except ValueError as error:
        if str(error).startswith("Duplicate key:"):
            raise LoadError(f"Duplicate key in file: {Path(display_path).as_posix()}") from error
        raise LoadError(f"Could not parse file: {Path(display_path).as_posix()}") from error
    if not isinstance(loaded, dict):
        raise LoadError(f"Expected mapping document: {Path(display_path).as_posix()}")
    return loaded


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


def _reject_duplicate_json_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    loaded: dict[str, Any] = {}
    for key, value in pairs:
        if key in loaded:
            raise ValueError(f"Duplicate key: {key}")
        loaded[key] = value
    return loaded


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(f".{path.name}.tmp")
    temp.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    temp.replace(path)


def _sha256_file(path: Path) -> str:
    return f"sha256:{hashlib.sha256(path.read_bytes()).hexdigest()}"


def _mapping(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _sequence(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []
