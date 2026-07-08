from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from rvr_v3.loader import LoadError, load_locators, load_runtime_config, load_scenario
from rvr_v3.runner import run
from rvr_v3.trace import API_VERSION
from rvr_v3.validation import _canonical_digest, _scenario_hash_payload, validate_documents


class ReleaseGateError(ValueError):
    def __init__(self, message: str, *, status: int = 1):
        super().__init__(message)
        self.status = status


def release_gate(
    *,
    automation_root: str | Path,
    scenario: str | Path,
    locators: str | Path,
    runtime_config: str | Path,
    fixture: str | Path,
    output_dir: str | Path,
    require_live: bool = False,
    latest_run_dir: str | Path | None = None,
    live_success_record: str | Path | None = None,
) -> dict[str, Any]:
    scenario_doc = load_scenario(automation_root, scenario)
    locator_doc = load_locators(automation_root, locators)
    runtime_doc = load_runtime_config(automation_root, runtime_config)
    validate_documents(scenario_doc, locator_doc, runtime_doc)
    _require_reviewed(scenario_doc.raw)

    scenario_hash = _canonical_digest(_scenario_hash_payload(scenario_doc.raw))
    locator_hash = _canonical_digest(locator_doc.raw)

    failed_result_written = False
    try:
        if live_success_record is not None:
            return _pass_live_gate(
                automation_root,
                output_dir,
                _load_json_under_root(automation_root, live_success_record),
                scenario_hash=scenario_hash,
                locator_hash=locator_hash,
            )

        if latest_run_dir is not None:
            run_result = _load_json_under_root(automation_root, Path(latest_run_dir) / "result.json")
            if run_result.get("proofMode") == "live":
                return _pass_live_gate(
                    automation_root,
                    output_dir,
                    run_result,
                    scenario_hash=scenario_hash,
                    locator_hash=locator_hash,
                )
            if require_live:
                _write_failed_gate_result(
                    automation_root,
                    output_dir,
                    scenario_hash=scenario_hash,
                    locator_hash=locator_hash,
                    proof_mode=str(run_result.get("proofMode", "fixture")),
                    message="release-gate requires live proof with passed executionStatus",
                    run_id=run_result.get("runId", ""),
                )
                failed_result_written = True
                raise ReleaseGateError("release-gate requires live proof with passed executionStatus", status=2)
            if _fixture_execution_status(run_result) != "passed":
                _write_failed_gate_result(
                    automation_root,
                    output_dir,
                    scenario_hash=scenario_hash,
                    locator_hash=locator_hash,
                    proof_mode=str(run_result.get("proofMode", "fixture")),
                    message="fixture run result executionStatus must be passed",
                    run_id=run_result.get("runId", ""),
                )
                failed_result_written = True
                raise ReleaseGateError("fixture run result executionStatus must be passed", status=2)
            result = _fixture_result(scenario_hash=scenario_hash, locator_hash=locator_hash, run_result=run_result)
            _write_gate_result(automation_root, output_dir, result)
            return result
    except Exception as error:
        if require_live and not failed_result_written:
            _write_failed_gate_result(
                automation_root,
                output_dir,
                scenario_hash=scenario_hash,
                locator_hash=locator_hash,
                proof_mode="live",
                message=str(error),
            )
        raise

    if require_live:
        _write_failed_gate_result(
            automation_root,
            output_dir,
            scenario_hash=scenario_hash,
            locator_hash=locator_hash,
            proof_mode="fixture",
            message="release-gate requires live proof with passed executionStatus",
        )
        raise ReleaseGateError("release-gate requires live proof with passed executionStatus", status=2)
    run_result = run(
        automation_root=automation_root,
        scenario=scenario,
        locators=locators,
        runtime_config=runtime_config,
        fixture=fixture,
        output_dir=output_dir,
        proof_mode="fixture",
    )
    result = _fixture_result(scenario_hash=scenario_hash, locator_hash=locator_hash, run_result=run_result)
    _write_gate_result(automation_root, output_dir, result)
    return result


def _pass_live_gate(
    automation_root: str | Path,
    output_dir: str | Path,
    live_record: dict[str, Any],
    *,
    scenario_hash: str,
    locator_hash: str,
) -> dict[str, Any]:
    _validate_live_record(live_record, scenario_hash=scenario_hash, locator_hash=locator_hash)
    result = {
        "proofMode": "live",
        "executionStatus": "passed",
        "releaseReady": True,
        "scenarioHash": scenario_hash,
        "locatorHash": locator_hash,
    }
    _write_gate_result(automation_root, output_dir, result)
    return result


def _fixture_result(
    *,
    scenario_hash: str,
    locator_hash: str,
    run_result: dict[str, Any],
) -> dict[str, Any]:
    return {
        "proofMode": "fixture",
        "executionStatus": str(run_result.get("executionStatus", run_result.get("status", "passed"))),
        "releaseReady": False,
        "scenarioHash": scenario_hash,
        "locatorHash": locator_hash,
        "runId": run_result.get("runId", ""),
        "resultPath": run_result.get("resultPath", ""),
    }


def _write_failed_gate_result(
    automation_root: str | Path,
    output_dir: str | Path,
    *,
    scenario_hash: str,
    locator_hash: str,
    proof_mode: str,
    message: str,
    run_id: Any = "",
) -> None:
    result: dict[str, Any] = {
        "proofMode": proof_mode,
        "executionStatus": "failed",
        "releaseReady": False,
        "scenarioHash": scenario_hash,
        "locatorHash": locator_hash,
        "error": message,
    }
    if run_id:
        result["runId"] = run_id
    _write_gate_result(automation_root, output_dir, result)


def _require_reviewed(scenario: dict[str, Any]) -> None:
    review = _mapping(_mapping(scenario.get("metadata")).get("review"))
    if review.get("state") != "reviewed":
        raise ReleaseGateError("release-gate requires reviewed scenario", status=2)


def _validate_live_record(record: dict[str, Any], *, scenario_hash: str, locator_hash: str) -> None:
    if record.get("apiVersion") != API_VERSION:
        raise ReleaseGateError(f"Invalid live success record apiVersion: {record.get('apiVersion')}", status=2)
    if record.get("kind") != "RunResult":
        raise ReleaseGateError(f"Invalid live success record kind: {record.get('kind')}", status=2)
    if record.get("proofMode") != "live":
        raise ReleaseGateError("Live success record proofMode must be live", status=2)
    if _execution_status(record) != "passed":
        raise ReleaseGateError("Live success record executionStatus must be passed", status=2)
    if record.get("scenarioHash") != scenario_hash:
        raise ReleaseGateError("Live success record scenarioHash does not match current scenario", status=2)
    if record.get("locatorHash") != locator_hash:
        raise ReleaseGateError("Live success record locatorHash does not match current locators", status=2)


def _execution_status(record: dict[str, Any]) -> str:
    return str(record.get("executionStatus", ""))


def _fixture_execution_status(record: dict[str, Any]) -> str:
    return str(record.get("executionStatus", record.get("status", "")))


def _write_gate_result(automation_root: str | Path, output_dir: str | Path, result: dict[str, Any]) -> None:
    output_root = _resolve_path_under_root(automation_root, output_dir, must_exist=False)
    output_root.mkdir(parents=True, exist_ok=True)
    payload = {
        "apiVersion": API_VERSION,
        "kind": "ReleaseGateResult",
        **result,
    }
    (output_root / "release-gate-result.json").write_text(
        json.dumps(payload, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def _load_json_under_root(automation_root: str | Path, path: str | Path) -> dict[str, Any]:
    target = _resolve_path_under_root(automation_root, path, must_exist=True)
    try:
        loaded = json.loads(target.read_text(encoding="utf-8"), object_pairs_hook=_reject_duplicate_json_keys)
    except ValueError as error:
        if str(error).startswith("Duplicate key:"):
            raise LoadError(f"Duplicate key in file: {Path(path).as_posix()}") from error
        raise LoadError(f"Could not parse file: {Path(path).as_posix()}") from error
    if not isinstance(loaded, dict):
        raise LoadError(f"Expected mapping document: {Path(path).as_posix()}")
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


def _mapping(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}
