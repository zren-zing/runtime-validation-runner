from __future__ import annotations

import hashlib
import json
import re
import uuid
from copy import deepcopy
from pathlib import Path
from typing import Any, Protocol

from rvr_v3 import runner
from rvr_v3.evidence import EvidenceBundle
from rvr_v3.export import export_drafts
from rvr_v3.loader import LoadError, load_locators, load_runtime_config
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
        del role, prompt
        if not self._responses:
            raise WorkflowError("SubAgent script exhausted", status=2)
        return deepcopy(self._responses.pop(0))


def author(
    *,
    automation_root: str | Path,
    goal: str,
    locators: str | Path,
    runtime_config: str | Path,
    fixture: str | Path,
    output_dir: str | Path,
    subagent_io: SubAgentIO,
    max_iterations: int = 8,
) -> dict[str, object]:
    if max_iterations < 1:
        raise WorkflowError("max iterations must be at least 1", status=2)

    _validate_runtime_inputs(automation_root, locators, runtime_config)
    output_root = runner._resolve_path_under_root(automation_root, output_dir, must_exist=False)
    entries: list[dict[str, Any]] = []
    transcript: list[dict[str, object]] = []
    last_observation: dict[str, Any] | None = None

    for iteration in range(1, max_iterations + 1):
        observation = _runner_observe(
            automation_root=automation_root,
            fixture=fixture,
            output_root=output_root,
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
        response = _request_subagent(subagent_io, prompt, transcript)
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
            _execute_action(
                automation_root=automation_root,
                locators=locators,
                fixture=fixture,
                output_root=output_root,
                entries=entries,
                options=_mapping(plan.get("requiredOptions")),
            )
            last_observation = entries[-1] if entries and entries[-1].get("action") == "observe" else last_observation
            continue
        if command == "export":
            return _complete_author_run(
                automation_root=automation_root,
                fixture=fixture,
                output_root=output_root,
                goal=goal,
                entries=entries,
                last_observation=last_observation,
                transcript=transcript,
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


def _request_subagent(
    subagent_io: SubAgentIO,
    prompt: dict[str, object],
    transcript: list[dict[str, object]],
) -> dict[str, object]:
    try:
        response = subagent_io.request("scenario-explorer", _sanitize(prompt))
    except WorkflowError:
        raise
    except Exception as error:
        raise WorkflowError(f"SubAgent request failed: {error}", status=1) from error

    transcript.append(
        {
            "role": "scenario-explorer",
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
    fixture: str | Path,
    output_root: Path,
    entries: list[dict[str, Any]],
    options: dict[str, Any],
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
    try:
        result = runner.act(
            automation_root=automation_root,
            locators=locators,
            target=target,
            action=action,
            fixture=fixture,
            output_dir=gate_dir.relative_to(Path(automation_root).resolve()),
            postcondition=postcondition_path.relative_to(Path(automation_root).resolve())
            if action in runner.MUTATING_ACTIONS
            else None,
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

    for entry in action_entries:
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
        )
    )


def _complete_author_run(
    *,
    automation_root: str | Path,
    fixture: str | Path,
    output_root: Path,
    goal: str,
    entries: list[dict[str, Any]],
    last_observation: dict[str, Any] | None,
    transcript: list[dict[str, object]],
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
    export_dir = output_root / "generated"
    export_result = export_drafts(
        automation_root=automation_root,
        trace=bundle.trace_path.relative_to(Path(automation_root).resolve()),
        output_dir=export_dir.relative_to(Path(automation_root).resolve()),
    )
    review_dir = output_root / "review"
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
        raise WorkflowError(
            f"prove-locators failed: {error}; failure artifact: {failure_path}",
            status=getattr(error, "status", 1),
        ) from error
    return {
        "status": "passed",
        "runId": bundle.run_id,
        "tracePath": str(bundle.trace_path),
        "transcriptPath": str(transcript_path),
        **export_result,
        **proof_result,
    }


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


def _runner_observe(
    *,
    automation_root: str | Path,
    fixture: str | Path,
    output_root: Path,
) -> dict[str, Any]:
    observe_dir = output_root / ".author-observe" / f"observe-{uuid.uuid4().hex}"
    try:
        result = runner.observe(
            automation_root=automation_root,
            fixture=fixture,
            output_dir=observe_dir.relative_to(Path(automation_root).resolve()),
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
