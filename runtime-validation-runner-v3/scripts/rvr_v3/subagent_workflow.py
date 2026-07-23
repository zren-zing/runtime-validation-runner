from __future__ import annotations

import hashlib
import json
import re
import uuid
from copy import deepcopy
from pathlib import Path
from typing import Any, Protocol

from rvr_v3 import runner
from rvr_v3.diagnostics import DiagnosisError, write_diagnosis
from rvr_v3.evidence import EvidenceBundle
from rvr_v3.export import export_drafts
from rvr_v3.locator_bootstrap import bootstrap_locators
from rvr_v3.loader import LoadError, load_locators, load_mapping_file, load_runtime_config
from rvr_v3.release_gate import release_gate
from rvr_v3.review import promote_review
from rvr_v3.review import _canonical_digest, _scenario_hash_payload
from rvr_v3.safety_review import SafetyReviewError, write_safety_review_report
from rvr_v3.subagent_contracts import (
    ContractError,
    command_plan_from_subagent_output,
    validate_subagent_output,
)
from rvr_v3.trace import REDACTED_SECRET_MARKER, write_trace
from rvr_v3.uniqueness import UniquenessProofError, prove_locators


class WorkflowError(ValueError):
    def __init__(self, message: str, *, status: int = 1):
        super().__init__(message)
        self.status = status


class SubAgentIO(Protocol):
    def request(self, role: str, prompt: dict[str, object]) -> dict[str, object]: ...


class InMemorySubAgentIO:
    def __init__(self, responses: list[dict[str, object]]):
        self._responses = [deepcopy(response) for response in responses]
        self.requests: list[dict[str, object]] = []

    def request(self, role: str, prompt: dict[str, object]) -> dict[str, object]:
        self.requests.append({"role": role, "prompt": deepcopy(prompt)})
        if not self._responses:
            raise WorkflowError("SubAgent script exhausted", status=2)
        return deepcopy(self._responses.pop(0))


class JsonlSubAgentIO:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self._responses = _load_jsonl(self.path)

    def request(self, role: str, prompt: dict[str, object]) -> dict[str, object]:
        if not self._responses:
            raise WorkflowError("SubAgent script exhausted", status=2)
        response = deepcopy(self._responses.pop(0))
        if role == "safety-reviewer":
            response = _expand_safety_placeholders(response, prompt)
        return response


def author(
    *,
    automation_root: str | Path,
    goal: str,
    locators: str | Path | None = None,
    bootstrap_locators: bool = False,
    runtime_config: str | Path,
    fixture: str | Path,
    output_dir: str | Path,
    generated_output_dir: str | Path | None = None,
    subagent_io: SubAgentIO,
    max_iterations: int = 8,
) -> dict[str, object]:
    if max_iterations < 1:
        raise WorkflowError("max iterations must be at least 1", status=2)

    output_root = runner._resolve_path_under_root(automation_root, output_dir, must_exist=False)
    generated_root = _resolve_generated_output_dir(output_root, generated_output_dir)
    locators_for_author, bootstrap_result = _resolve_author_locators(
        automation_root=automation_root,
        locators=locators,
        bootstrap=bootstrap_locators,
        fixture=fixture,
        generated_root=generated_root,
    )
    _validate_runtime_inputs(automation_root, locators_for_author, runtime_config)
    entries: list[dict[str, Any]] = []
    transcript: list[dict[str, object]] = []
    last_observation: dict[str, Any] | None = None
    # Keep one fixture session across author iterations so transition effects
    # remain visible to the next explicit wait/action gate.
    fixture_backend = runner._load_fixture_backend(automation_root, fixture)

    for iteration in range(1, max_iterations + 1):
        try:
            observation = _runner_observe(
                automation_root=automation_root,
                fixture=fixture,
                output_root=output_root,
                backend=fixture_backend,
            )
        except Exception as error:
            _raise_with_diagnosis(
                automation_root=automation_root,
                output_root=output_root,
                failed_command="observe",
                error=error,
                subagent_io=subagent_io,
                transcript=transcript,
            )
        last_observation = observation
        if not entries:
            entries.append(observation)
        prompt = {
            "goal": goal,
            "observation": observation,
            "traceSummary": _trace_summary(entries),
            "iteration": iteration,
        }
        response = _request_subagent(subagent_io, "scenario-explorer", prompt, transcript)
        plan = _validated_plan(response)

        if plan.get("status") == "blocked":
            return {
                "status": "blocked",
                "reason": str(plan.get("reason", "")),
                "transcript": _sanitize(transcript),
            }

        command = plan.get("command")
        if command == "observe":
            if entries[-1].get("action") != "observe":
                entries.append(observation)
            continue
        if command == "act":
            try:
                _execute_action(
                    automation_root=automation_root,
                    locators=locators_for_author,
                    runtime_config=runtime_config,
                    fixture=fixture,
                    output_root=output_root,
                    entries=entries,
                    options=_mapping(plan.get("requiredOptions")),
                    backend=fixture_backend,
                )
            except Exception as error:
                _raise_with_diagnosis(
                    automation_root=automation_root,
                    output_root=output_root,
                    failed_command="act",
                    error=error,
                    subagent_io=subagent_io,
                    transcript=transcript,
                )
            last_observation = entries[-1] if entries and entries[-1].get("action") == "observe" else last_observation
            continue
        if command == "export":
            return _complete_author_run(
                automation_root=automation_root,
                fixture=fixture,
                output_root=output_root,
                generated_root=generated_root,
                goal=goal,
                runtime_config=runtime_config,
                entries=entries,
                last_observation=last_observation,
                transcript=transcript,
                subagent_io=subagent_io,
                locator_candidate_path=Path(str(bootstrap_result["candidatePath"])) if bootstrap_result else None,
            )
        raise WorkflowError(f"Unsupported SubAgent command plan: {command}", status=2)

    raise WorkflowError("Author workflow exceeded max iterations", status=2)


def _validate_runtime_inputs(
    automation_root: str | Path,
    locators: str | Path,
    runtime_config: str | Path,
) -> None:
    try:
        locator_doc = load_locators(automation_root, locators)
        runtime_doc = load_runtime_config(automation_root, runtime_config)
    except LoadError as error:
        if "runtime" in str(runtime_config).lower() or "Runtime" in str(error):
            raise WorkflowError(f"Runtime config is required before author review path: {error}", status=2) from error
        raise WorkflowError(str(error), status=2) from error

    if runtime_doc.raw.get("evidence", {}).get("mode") != "redacted-summary":
        raise WorkflowError("Runtime config evidence.mode must be redacted-summary", status=2)
    if not isinstance(locator_doc.raw.get("locators"), dict):
        raise WorkflowError("Expected locators mapping", status=2)


def _resolve_author_locators(
    *,
    automation_root: str | Path,
    locators: str | Path | None,
    bootstrap: bool,
    fixture: str | Path,
    generated_root: Path,
) -> tuple[str | Path, dict[str, object] | None]:
    if bootstrap and locators is not None:
        raise WorkflowError("author accepts either --locators or --bootstrap-locators, not both", status=2)
    if not bootstrap and locators is None:
        raise WorkflowError("author requires --locators or --bootstrap-locators", status=2)
    if locators is not None:
        return locators, None

    root = Path(automation_root).resolve()
    try:
        bootstrap_result = bootstrap_locators(
            automation_root=automation_root,
            fixture=fixture,
            output_dir=generated_root.relative_to(root),
        )
    except Exception as error:
        if isinstance(error, WorkflowError):
            raise
        raise WorkflowError(f"Locator bootstrap failed: {error}", status=getattr(error, "status", 2)) from error
    return Path(str(bootstrap_result["candidatePath"])).relative_to(root), bootstrap_result


def _request_subagent(
    subagent_io: SubAgentIO,
    role: str,
    prompt: dict[str, object],
    transcript: list[dict[str, object]],
) -> dict[str, object]:
    try:
        response = subagent_io.request(role, _sanitize(prompt))
    except WorkflowError:
        raise
    except Exception as error:
        raise WorkflowError(f"SubAgent request failed: {error}", status=1) from error

    transcript.append(
        {
            "role": role,
            "prompt": _sanitize(prompt),
            "response": _sanitize(response),
        }
    )
    return response


def _validated_plan(response: dict[str, object]) -> dict[str, object]:
    try:
        validate_subagent_output("scenario-explorer", response)
        plan = command_plan_from_subagent_output("scenario-explorer", response)
    except ContractError as error:
        raise WorkflowError(f"SubAgent output failed validation: {error}", status=2) from error
    if plan.get("command") == "act" and isinstance(response.get("reason"), str):
        options = _mapping(plan.get("requiredOptions"))
        plan = {**plan, "requiredOptions": {**options, "reason": response["reason"]}}
    return plan


def _execute_action(
    *,
    automation_root: str | Path,
    locators: str | Path,
    runtime_config: str | Path,
    fixture: str | Path,
    output_root: Path,
    entries: list[dict[str, Any]],
    options: dict[str, Any],
    backend: Any,
) -> None:
    action = _required_option(options, "action")
    target = _required_option(options, "target")
    postcondition = _mapping(options.get("postcondition"))
    if not postcondition:
        raise WorkflowError("SubAgent act plan requires postcondition", status=2)

    gate_dir = output_root / ".author-gates" / f"gate-{uuid.uuid4().hex}"
    postcondition_path = gate_dir / "postcondition.json"
    postcondition_path.parent.mkdir(parents=True, exist_ok=True)
    postcondition_path.write_text(
        json.dumps(postcondition, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    secret_ref = _action_secret_ref(options)
    try:
        result = runner.act(
            automation_root=automation_root,
            locators=locators,
            target=target,
            action=action,
            fixture=fixture,
            output_dir=gate_dir.relative_to(Path(automation_root).resolve()),
            postcondition=postcondition_path.relative_to(Path(automation_root).resolve())
            if action in runner.MUTATING_ACTIONS or action == "wait"
            else None,
            value=_action_value(options),
            secret_ref=secret_ref,
            delta_x=options.get("deltaX", 0),
            delta_y=options.get("deltaY", 0),
            runtime_config=Path(runtime_config).relative_to(Path(automation_root).resolve())
            if secret_ref is not None and Path(runtime_config).is_absolute()
            else runtime_config if secret_ref is not None else None,
            backend=backend,
        )
    except Exception as error:
        raise WorkflowError(f"Runner act gate failed: {error}", status=getattr(error, "status", 1)) from error

    trace_path = result.get("tracePath")
    if not isinstance(trace_path, str):
        _remove_gate_dir(gate_dir)
        raise WorkflowError("Runner act did not return tracePath", status=1)
    try:
        action_entries = _runner_action_entries(trace_path)
    finally:
        _remove_gate_dir(gate_dir)

    if action == "wait":
        wait_entry: dict[str, Any] = {
            "action": "wait",
            "target": target,
            "property": postcondition["property"],
            "equals": postcondition["equals"],
            "explicit": True,
        }
        if isinstance(options.get("reason"), str):
            wait_entry["reason"] = options["reason"]
        entries.append(wait_entry)
    for entry in action_entries if action != "wait" else []:
        copied = deepcopy(entry)
        if isinstance(options.get("reason"), str):
            copied["reason"] = options["reason"]
        copied["postcondition"] = deepcopy(postcondition)
        entries.append(copied)
    entries.append(
        _runner_observe(
            automation_root=automation_root,
            fixture=fixture,
            output_root=output_root,
            backend=backend,
        )
    )


def _action_value(options: dict[str, Any]) -> str | None:
    value = options.get("value")
    return value if isinstance(value, str) else None


def _action_secret_ref(options: dict[str, Any]) -> str | None:
    value = options.get("value")
    if isinstance(value, dict) and isinstance(value.get("secretRef"), str):
        return value["secretRef"]
    return None


def _complete_author_run(
    *,
    automation_root: str | Path,
    fixture: str | Path,
    output_root: Path,
    generated_root: Path,
    goal: str,
    runtime_config: str | Path,
    entries: list[dict[str, Any]],
    last_observation: dict[str, Any] | None,
    transcript: list[dict[str, object]],
    subagent_io: SubAgentIO,
    locator_candidate_path: Path | None = None,
) -> dict[str, object]:
    bundle = EvidenceBundle.create(output_root, run_id=f"run-{uuid.uuid4().hex}")
    state = _mapping(last_observation.get("state")) if isinstance(last_observation, dict) else {}
    state_path = bundle.write_sanitized_artifact("state.json", _sanitize(state))
    transcript_path = bundle.write_sanitized_artifact("workflow-transcript.json", _sanitize(transcript))
    state_digest = _sha256_file(state_path)
    transcript_digest = _sha256_file(transcript_path)
    scenario_id = f"generated:{goal}"
    write_trace(
        bundle.trace_path,
        run_id=bundle.run_id,
        scenario_id=scenario_id,
        status="passed",
        proof_mode="fixture",
        entries=entries,
        artifact_hashes={state_path: state_digest, transcript_path: transcript_digest},
        evidence_root=bundle.root,
    )
    bundle.write_summary(
        scenario_id=scenario_id,
        status="passed",
        proof_mode="fixture",
        sanitized_artifacts=[state_path, transcript_path],
        restricted_artifacts=[],
        artifact_hashes={state_path: state_digest, transcript_path: transcript_digest},
    )
    root = Path(automation_root).resolve()
    try:
        export_result = export_drafts(
            automation_root=automation_root,
            trace=bundle.trace_path.relative_to(root),
            output_dir=generated_root.relative_to(root),
        )
    except Exception as error:
        _raise_with_diagnosis(
            automation_root=automation_root,
            output_root=output_root,
            failed_command="export",
            error=error,
            subagent_io=subagent_io,
            transcript=transcript,
            evidence_paths=[bundle.trace_path],
        )
    review_dir = output_root / "review"
    try:
        safety_result = _write_author_safety_review(
            automation_root=automation_root,
            review_dir=review_dir,
            export_result=export_result,
            trace_path=bundle.trace_path,
            goal=goal,
            runtime_config=runtime_config,
            transcript=transcript,
            subagent_io=subagent_io,
        )
    except Exception as error:
        _raise_with_diagnosis(
            automation_root=automation_root,
            output_root=output_root,
            failed_command="safety-review",
            error=error,
            subagent_io=subagent_io,
            transcript=transcript,
            evidence_paths=[
                review_dir / "safety-review-failure.json",
                review_dir / "safety-review-report.json",
            ],
            safe_to_rerun=False,
        )
    try:
        proof_result = prove_locators(
            automation_root=automation_root,
            scenario=Path(str(export_result["scenarioPath"])).relative_to(Path(automation_root).resolve()),
            locators=Path(str(export_result["locatorPath"])).relative_to(Path(automation_root).resolve()),
            fixture=fixture,
            output_dir=review_dir.relative_to(Path(automation_root).resolve()),
        )
    except (LoadError, UniquenessProofError) as error:
        failure_path = _write_uniqueness_failure(review_dir, error)
        _raise_with_diagnosis(
            automation_root=automation_root,
            output_root=output_root,
            failed_command="prove-locators",
            error=WorkflowError(
                f"prove-locators failed: {error}; failure artifact: {failure_path}",
                status=getattr(error, "status", 1),
            ),
            subagent_io=subagent_io,
            transcript=transcript,
            evidence_paths=[failure_path],
        )
    try:
        _reject_manual_reviewed_artifacts(
            scenario_path=Path(str(export_result["scenarioPath"])),
            locator_path=Path(str(export_result["locatorPath"])),
        )
    except WorkflowError as error:
        _raise_with_diagnosis(
            automation_root=automation_root,
            output_root=output_root,
            failed_command="review",
            error=error,
            subagent_io=subagent_io,
            transcript=transcript,
            evidence_paths=[
                Path(str(safety_result["reportPath"])),
                Path(str(proof_result["proofPath"])),
                bundle.trace_path,
            ],
            safe_to_rerun=False,
        )
    reviewed_dir = output_root / "reviewed"
    reviewed_scenario_path = reviewed_dir / "reviewed-scenario.yaml"
    reviewed_locator_path = reviewed_dir / "reviewed-locators.yaml"
    _copy_artifact(Path(str(export_result["scenarioPath"])), reviewed_scenario_path)
    _copy_artifact(Path(str(export_result["locatorPath"])), reviewed_locator_path)
    try:
        review_result = promote_review(
            automation_root=automation_root,
            scenario=reviewed_scenario_path.relative_to(root),
            locators=reviewed_locator_path.relative_to(root),
            safety_report=Path(str(safety_result["reportPath"])).relative_to(root),
            trace=bundle.trace_path.relative_to(root),
            uniqueness_proof=Path(str(proof_result["proofPath"])).relative_to(root),
        )
    except Exception as error:
        _raise_with_diagnosis(
            automation_root=automation_root,
            output_root=output_root,
            failed_command="review",
            error=error,
            subagent_io=subagent_io,
            transcript=transcript,
            evidence_paths=[
                Path(str(safety_result["reportPath"])),
                Path(str(proof_result["proofPath"])),
                bundle.trace_path,
            ],
            safe_to_rerun=False if getattr(error, "status", 1) == 2 else True,
        )
    run_dir = output_root / "reviewed-run"
    try:
        run_result = runner.run(
            automation_root=automation_root,
            scenario=reviewed_scenario_path.relative_to(root),
            locators=reviewed_locator_path.relative_to(root),
            runtime_config=runtime_config,
            fixture=fixture,
            output_dir=run_dir.relative_to(root),
            proof_mode="fixture",
        )
    except Exception as error:
        _raise_with_diagnosis(
            automation_root=automation_root,
            output_root=output_root,
            failed_command="run",
            error=error,
            subagent_io=subagent_io,
            transcript=transcript,
            evidence_paths=[reviewed_scenario_path, reviewed_locator_path],
        )
    reviewed_run_result_path = run_dir / "result.json"
    _copy_run_result(Path(str(run_result["resultPath"])), reviewed_run_result_path)
    release_dir = output_root / "release"
    try:
        release_result = release_gate(
            automation_root=automation_root,
            scenario=reviewed_scenario_path.relative_to(root),
            locators=reviewed_locator_path.relative_to(root),
            runtime_config=runtime_config,
            fixture=fixture,
            output_dir=release_dir.relative_to(root),
            latest_run_dir=run_dir.relative_to(root),
            require_live=False,
        )
    except Exception as error:
        _raise_with_diagnosis(
            automation_root=automation_root,
            output_root=output_root,
            failed_command="release-gate",
            error=error,
            subagent_io=subagent_io,
            transcript=transcript,
            evidence_paths=[
                reviewed_run_result_path,
                release_dir / "release-gate-result.json",
            ],
            safe_to_rerun=False if getattr(error, "status", 1) == 2 else True,
        )
    result = {
        "status": "passed",
        "runId": bundle.run_id,
        "tracePath": str(bundle.trace_path),
        "transcriptPath": str(transcript_path),
        **export_result,
        "safetyReportPath": safety_result["reportPath"],
        **proof_result,
        "reviewedScenarioPath": str(reviewed_scenario_path),
        "reviewedLocatorPath": str(reviewed_locator_path),
        "reviewResult": review_result,
        "reviewedRunResultPath": str(reviewed_run_result_path),
        "releaseGateResultPath": str(release_dir / "release-gate-result.json"),
        "releaseGateStatus": release_result.get("executionStatus", ""),
    }
    if locator_candidate_path is not None:
        result["locatorCandidatePath"] = str(locator_candidate_path)
    return result


def _write_author_safety_review(
    *,
    automation_root: str | Path,
    review_dir: Path,
    export_result: dict[str, Any],
    trace_path: Path,
    goal: str,
    runtime_config: str | Path,
    transcript: list[dict[str, object]],
    subagent_io: SubAgentIO,
) -> dict[str, object]:
    root = Path(automation_root).resolve()
    scenario_path = Path(str(export_result["scenarioPath"]))
    locator_path = Path(str(export_result["locatorPath"]))
    manifest_path = Path(str(export_result["manifestPath"]))
    try:
        prompt = {
            "goal": goal,
            "scenarioPath": str(export_result["scenarioPath"]),
            "locatorPath": str(export_result["locatorPath"]),
            "tracePath": str(trace_path),
            "manifestPath": str(export_result["manifestPath"]),
            "traceHash": str(export_result["traceHash"]),
            "hashes": {
                "traceHash": str(export_result["traceHash"]),
                "scenarioHash": _yaml_hash(scenario_path, scenario=True, automation_root=root),
                "locatorHash": _yaml_hash(locator_path, scenario=False, automation_root=root),
            },
            "scenario": _load_yaml_mapping(scenario_path, automation_root=root),
            "locators": _load_yaml_mapping(locator_path, automation_root=root),
            "traceSummary": _safety_trace_summary(trace_path, automation_root=root),
            "manifest": _load_json_mapping(manifest_path, automation_root=root),
            "evidence": {
                "manifestPath": str(manifest_path),
                "references": _evidence_references_from_manifest(manifest_path, automation_root=root),
            },
            "runtimeConfig": _runtime_config_shape(automation_root, runtime_config),
            "intendedEnvironment": _intended_environment_shape(automation_root, runtime_config, trace_path),
            "outputDir": str(review_dir),
        }
        response = _request_subagent(subagent_io, "safety-reviewer", prompt, transcript)
        result = write_safety_review_report(
            automation_root=automation_root,
            scenario=Path(str(export_result["scenarioPath"])).relative_to(root),
            locators=Path(str(export_result["locatorPath"])).relative_to(root),
            trace=trace_path.relative_to(root),
            subagent_report=response,
            output_dir=review_dir.relative_to(root),
        )
    except (ContractError, LoadError, SafetyReviewError, WorkflowError) as error:
        failure_path = _write_safety_failure(review_dir, error, automation_root=root)
        raise WorkflowError(
            f"safety-review failed: {error}; failure artifact: {failure_path}",
            status=getattr(error, "status", 2),
        ) from error

    if result.get("status") != "passed":
        failure_path = _write_safety_failure(
            review_dir,
            WorkflowError("safety-reviewer report has blocking findings", status=2),
            automation_root=root,
            report_path=Path(str(result["reportPath"])),
        )
        raise WorkflowError(
            f"safety-reviewer report has blocking findings; failure artifact: {failure_path}",
            status=2,
        )
    return result


def _write_safety_failure(
    output_dir: Path,
    error: Exception,
    *,
    automation_root: Path,
    report_path: Path | None = None,
) -> Path:
    output_dir.mkdir(parents=True, exist_ok=True)
    stale_proof = output_dir / "uniqueness-proof.json"
    if stale_proof.exists():
        stale_proof.unlink()
    path = output_dir / "safety-review-failure.json"
    payload: dict[str, object] = {
        "apiVersion": "runtime-validation-runner-v3/v1",
        "kind": "SafetyReviewFailure",
        "status": "failed",
        "failedCommand": "safety-review",
        "error": _safe_error_message(error, automation_root),
        "safeToRerun": True,
    }
    if report_path is not None:
        payload["reportPath"] = _display_path(report_path, automation_root)
    temp = path.with_name(f".{path.name}.tmp")
    temp.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    temp.replace(path)
    return path


def _write_uniqueness_failure(output_dir: Path, error: Exception) -> Path:
    output_dir.mkdir(parents=True, exist_ok=True)
    stale_proof = output_dir / "uniqueness-proof.json"
    if stale_proof.exists():
        stale_proof.unlink()
    path = output_dir / "uniqueness-failure.json"
    payload = {
        "apiVersion": "runtime-validation-runner-v3/v1",
        "kind": "UniquenessFailure",
        "status": "failed",
        "failedCommand": "prove-locators",
        "error": _sanitize(str(error)),
        "safeToRerun": True,
    }
    temp = path.with_name(f".{path.name}.tmp")
    temp.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    temp.replace(path)
    return path


def _copy_artifact(source: Path, destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    temp = destination.with_name(f".{destination.name}.tmp")
    temp.write_bytes(source.read_bytes())
    temp.replace(destination)


def _copy_run_result(source: Path, destination: Path) -> None:
    payload = load_mapping_file(source, _display_path(source))
    if "executionStatus" not in payload and isinstance(payload.get("status"), str):
        payload = {**payload, "executionStatus": payload["status"]}
    destination.parent.mkdir(parents=True, exist_ok=True)
    temp = destination.with_name(f".{destination.name}.tmp")
    temp.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    temp.replace(destination)


def _reject_manual_reviewed_artifacts(*, scenario_path: Path, locator_path: Path) -> None:
    scenario = _load_yaml_mapping(scenario_path)
    review = _mapping(_mapping(scenario.get("metadata")).get("review"))
    if review.get("state") == "reviewed":
        raise WorkflowError("Generated scenario must not have reviewed state before review command", status=2)
    locators = _mapping(_load_yaml_mapping(locator_path).get("locators"))
    for target, locator in locators.items():
        bridge = _mapping(_mapping(locator).get("bridge"))
        locator_review = _mapping(bridge.get("review"))
        if locator_review.get("state") == "reviewed":
            raise WorkflowError(
                f"Generated locator {target} must not have reviewed state before review command",
                status=2,
            )


def _raise_with_diagnosis(
    *,
    automation_root: str | Path,
    output_root: Path,
    failed_command: str,
    error: Exception,
    subagent_io: SubAgentIO,
    transcript: list[dict[str, object]],
    evidence_paths: list[Path] | None = None,
    safe_to_rerun: bool = True,
) -> None:
    root = Path(automation_root).resolve()
    evidence = [
        _display_path(path, root)
        for path in (evidence_paths or [])
        if path.exists()
    ]
    failure_context: dict[str, object] = {
        "apiVersion": "runtime-validation-runner-v3/v1",
        "kind": "FailureContext",
        "failedCommand": failed_command,
        "error": _safe_error_message(error, root),
        "evidencePaths": evidence,
        "safeToRerun": safe_to_rerun,
    }
    prompt = {
        "failureContext": failure_context,
        "allowedRecommendedCommands": ["validate", "observe", "run"],
        "forbiddenRecommendedCommands": ["act"],
        "outputDir": str(output_root / "diagnostics"),
    }

    try:
        response = _request_subagent(subagent_io, "failure-diagnoser", prompt, transcript)
        diagnosis = write_diagnosis(
            automation_root=automation_root,
            failure_context=_sanitize(failure_context),
            subagent_report=response,
            output_dir=(output_root / "diagnostics").relative_to(root),
        )
    except (ContractError, DiagnosisError, LoadError, WorkflowError) as diagnosis_error:
        raise WorkflowError(
            f"{failed_command} failed: {_safe_error_message(error, root)}; "
            f"failure diagnosis failed: {diagnosis_error}",
            status=getattr(error, "status", 1),
        ) from error

    message = (
        f"{failed_command} failed: {_safe_error_message(error, root)}; "
        f"diagnosis artifact: {diagnosis['diagnosisPath']}"
    )
    if isinstance(diagnosis.get("recommendedCommand"), str):
        message = f"{message}; recommended command: {diagnosis['recommendedCommand']}"
    raise WorkflowError(message, status=getattr(error, "status", 1)) from error


def _runner_observe(
    *,
    automation_root: str | Path,
    fixture: str | Path,
    output_root: Path,
    backend: Any | None = None,
) -> dict[str, Any]:
    observe_dir = output_root / ".author-observe" / f"observe-{uuid.uuid4().hex}"
    try:
        result = runner.observe(
            automation_root=automation_root,
            fixture=fixture,
            output_dir=observe_dir.relative_to(Path(automation_root).resolve()),
            backend=backend,
        )
        summary_path = result.get("summaryPath")
        if not isinstance(summary_path, str):
            raise WorkflowError("Runner observe did not return summaryPath", status=1)
        summary = json.loads(Path(summary_path).read_text(encoding="utf-8"))
        sanitized_artifacts = summary.get("sanitizedArtifacts")
        if not isinstance(sanitized_artifacts, list) or not sanitized_artifacts:
            raise WorkflowError("Runner observe did not write sanitized state", status=1)
        state_path = Path(summary_path).parent / str(sanitized_artifacts[0])
        return {"action": "observe", "state": json.loads(state_path.read_text(encoding="utf-8"))}
    finally:
        _remove_gate_dir(observe_dir)


def _runner_action_entries(trace_path: str | Path) -> list[dict[str, Any]]:
    trace = json.loads(Path(trace_path).read_text(encoding="utf-8"))
    entries = trace.get("entries")
    if not isinstance(entries, list):
        raise WorkflowError("Runner act trace has no entries", status=1)
    return [
        deepcopy(entry)
        for entry in entries
        if isinstance(entry, dict) and entry.get("action") not in {"observe", "wait"}
    ]


def _trace_summary(entries: list[dict[str, Any]]) -> list[dict[str, object]]:
    return [
        {key: deepcopy(entry[key]) for key in ("action", "target") if key in entry}
        for entry in entries
        if isinstance(entry.get("action"), str)
    ]


def _required_option(options: dict[str, Any], name: str) -> str:
    value = options.get(name)
    if not isinstance(value, str) or not value:
        raise WorkflowError(f"SubAgent act plan requires {name}", status=2)
    return value


def _resolve_generated_output_dir(output_root: Path, generated_output_dir: str | Path | None) -> Path:
    requested = Path("generated") if generated_output_dir is None else Path(generated_output_dir)
    root = output_root.resolve()
    target = requested.resolve() if requested.is_absolute() else (output_root / requested).resolve()
    if not target.is_relative_to(root):
        raise WorkflowError(
            f"generated output dir must stay under output dir: {requested.as_posix()}",
            status=2,
        )
    return target


def _load_jsonl(path: Path) -> list[dict[str, object]]:
    try:
        lines = path.read_text(encoding="utf-8-sig").splitlines()
    except OSError as error:
        raise WorkflowError(f"Could not read SubAgent script: {path}") from error

    responses: list[dict[str, object]] = []
    for index, line in enumerate(lines, start=1):
        if not line.strip():
            continue
        try:
            payload = json.loads(line)
        except json.JSONDecodeError as error:
            raise WorkflowError(f"Could not parse SubAgent script line {index}", status=2) from error
        if not isinstance(payload, dict):
            raise WorkflowError(f"SubAgent script line {index} must be a JSON object", status=2)
        responses.append(payload)
    return responses


def _load_yaml_mapping(path: Path, *, automation_root: Path | None = None) -> dict[str, Any]:
    return _load_mapping_artifact(path, automation_root=automation_root)


def _load_json_mapping(path: Path, *, automation_root: Path | None = None) -> dict[str, Any]:
    return _load_mapping_artifact(path, automation_root=automation_root)


def _load_mapping_artifact(path: Path, *, automation_root: Path | None = None) -> dict[str, Any]:
    try:
        return load_mapping_file(path, _display_path(path, automation_root))
    except LoadError as error:
        raise WorkflowError(str(error), status=1) from error


def _safety_trace_summary(trace_path: Path, *, automation_root: Path | None = None) -> dict[str, object]:
    trace = _load_json_mapping(trace_path, automation_root=automation_root)
    entries = trace.get("entries") if isinstance(trace.get("entries"), list) else []
    actions = [
        {key: deepcopy(entry[key]) for key in ("action", "target") if key in entry}
        for entry in entries
        if isinstance(entry, dict) and isinstance(entry.get("action"), str)
    ]
    return {
        "status": trace.get("status"),
        "proofMode": trace.get("proofMode"),
        "entryCount": len(entries),
        "actions": actions,
    }


def _evidence_references_from_manifest(
    manifest_path: Path,
    *,
    automation_root: Path | None = None,
) -> list[dict[str, Any]]:
    manifest = _load_json_mapping(manifest_path, automation_root=automation_root)
    references = manifest.get("evidenceReferences")
    if not isinstance(references, list):
        return []
    return [
        deepcopy(reference)
        for reference in references
        if isinstance(reference, dict) and not str(reference.get("path", "")).startswith("restricted/")
    ]


def _runtime_config_shape(automation_root: str | Path, runtime_config: str | Path) -> dict[str, Any]:
    runtime_doc = load_runtime_config(automation_root, runtime_config).raw
    shaped = {
        key: deepcopy(runtime_doc[key])
        for key in ("apiVersion", "kind", "metadata", "evidence")
        if key in runtime_doc
    }
    secrets = runtime_doc.get("secrets")
    if isinstance(secrets, dict):
        shaped["secrets"] = {
            str(name): {"name": str(name)}
            for name in sorted(secrets)
        }
    return shaped


def _intended_environment_shape(
    automation_root: str | Path,
    runtime_config: str | Path,
    trace_path: Path,
) -> dict[str, Any]:
    runtime_doc = load_runtime_config(automation_root, runtime_config).raw
    trace = _load_json_mapping(trace_path, automation_root=Path(automation_root).resolve())
    evidence = runtime_doc.get("evidence") if isinstance(runtime_doc.get("evidence"), dict) else {}
    return {
        "proofMode": trace.get("proofMode"),
        "runtimeMetadata": deepcopy(runtime_doc.get("metadata", {})),
        "evidenceMode": evidence.get("mode"),
    }


def _expand_safety_placeholders(
    response: dict[str, object],
    prompt: dict[str, object],
) -> dict[str, object]:
    expanded = deepcopy(response)
    replacements = {
        "__RVR_V3_TRACE_HASH__": _sha256_file_with_prefix(Path(str(prompt.get("tracePath", "")))),
        "__RVR_V3_SCENARIO_HASH__": _yaml_hash(Path(str(prompt.get("scenarioPath", ""))), scenario=True),
        "__RVR_V3_LOCATOR_HASH__": _yaml_hash(Path(str(prompt.get("locatorPath", ""))), scenario=False),
    }
    for key, value in list(expanded.items()):
        if isinstance(value, str) and value in replacements:
            expanded[key] = replacements[value]
    return expanded


def _yaml_hash(path: Path, *, scenario: bool, automation_root: Path | None = None) -> str:
    payload = _load_mapping_artifact(path, automation_root=automation_root)
    return _canonical_digest(_scenario_hash_payload(payload) if scenario else payload)


def _safe_error_message(error: Exception, automation_root: Path) -> str:
    message = str(error)
    root_text = str(automation_root.resolve())
    return message.replace(root_text, ".")


def _display_path(path: Path, automation_root: Path | None = None) -> str:
    if automation_root is not None:
        try:
            return path.resolve().relative_to(automation_root.resolve()).as_posix()
        except ValueError:
            pass
    return path.as_posix()


def _sanitize(value: Any, *, field_name: str = "") -> Any:
    if isinstance(value, dict):
        return {
            str(key): _sanitize(item, field_name=str(key))
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [_sanitize(item, field_name=field_name) for item in value]
    if _is_sensitive_field(field_name):
        return REDACTED_SECRET_MARKER
    if isinstance(value, str):
        return _redact_free_text(value)
    return value


def _is_sensitive_field(field_name: str) -> bool:
    normalized = field_name.replace("-", "_").lower()
    return any(part in normalized for part in ("password", "secret", "token", "key", "api_key", "apikey"))


def _redact_free_text(value: str) -> str:
    redacted = re.sub(
        r"(?i)\b(password|token|secret|api[_ -]?key|apikey|key)(\s*[:=]\s*|\s+)\S+",
        lambda match: f"{match.group(1)}{match.group(2)}{REDACTED_SECRET_MARKER}",
        value,
    )
    return redacted


def _mapping(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _remove_gate_dir(path: Path) -> None:
    if not path.exists():
        return
    for child in sorted(path.rglob("*"), reverse=True):
        if child.is_file():
            child.unlink()
        elif child.is_dir():
            child.rmdir()
    path.rmdir()
    parent = path.parent
    if parent.name in {".author-gates", ".author-observe"} and parent.exists() and not any(parent.iterdir()):
        parent.rmdir()


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _sha256_file_with_prefix(path: Path) -> str:
    return f"sha256:{hashlib.sha256(path.read_bytes()).hexdigest()}"
