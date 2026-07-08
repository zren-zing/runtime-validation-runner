from __future__ import annotations

import hashlib
import json
from copy import deepcopy
from pathlib import Path
from typing import Any

from rvr_v3.loader import LoadError, load_locators, load_scenario
from rvr_v3.review import _canonical_digest, _scenario_hash_payload
from rvr_v3.subagent_contracts import validate_subagent_output


class SafetyReviewError(ValueError):
    def __init__(self, message: str, *, status: int = 2):
        super().__init__(message)
        self.status = status


def write_safety_review_report(
    *,
    automation_root: str | Path,
    scenario: str | Path,
    locators: str | Path,
    trace: str | Path,
    subagent_report: dict[str, object],
    output_dir: str | Path,
) -> dict[str, object]:
    validate_subagent_output("safety-reviewer", subagent_report)

    scenario_doc = load_scenario(automation_root, scenario)
    locator_doc = load_locators(automation_root, locators)
    trace_path = _resolve_path_under_root(automation_root, trace, must_exist=True)
    destination = _resolve_path_under_root(automation_root, output_dir, must_exist=False)

    expected_hashes = {
        "traceHash": _sha256_file(trace_path),
        "scenarioHash": _canonical_digest(_scenario_hash_payload(scenario_doc.raw)),
        "locatorHash": _canonical_digest(locator_doc.raw),
    }
    for key, expected in expected_hashes.items():
        actual = subagent_report.get(key)
        if actual != expected:
            raise SafetyReviewError(f"Safety report {key} does not match current artifact")

    destination.mkdir(parents=True, exist_ok=True)
    report_path = destination / "safety-review-report.json"
    _atomic_write_json(report_path, deepcopy(subagent_report))

    return {
        "reportPath": str(report_path),
        "status": str(subagent_report["status"]),
    }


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


def _atomic_write_json(path: Path, payload: dict[str, object]) -> None:
    temp = path.with_name(f".{path.name}.tmp")
    temp.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    temp.replace(path)


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    return f"sha256:{digest}"
