from __future__ import annotations

import hashlib
import asyncio
import json
import math
import os
import re
import sys
import time
import uuid
from copy import deepcopy
from functools import wraps
from pathlib import Path
from typing import Any

from rvr_v3.bridge_client import BridgeClient
from rvr_v3.evidence import EvidenceBundle
from rvr_v3.fixture_bridge import SAFE_PROPERTIES, SENSITIVE_ROLES, FixtureBridge
from rvr_v3.jsonrpc import ERROR_INVALID_REQUEST, ERROR_TARGET_NOT_FOUND, JsonRpcError
from rvr_v3.loader import LoadError, load_locators, load_runtime_config, load_scenario
from rvr_v3.runtime_config_preflight import (
    ConfigPreflightError,
    require_live_run_config,
    require_secret_ref,
)
from rvr_v3.sanitizer import redact_inline_text, sanitize_artifact
from rvr_v3.trace import REDACTED_SECRET_MARKER, write_trace
from rvr_v3.test_data import GeneratedDataError, create_generated_test_data, expand_test_data_templates
from rvr_v3.validation import ValidationError, _canonical_digest, _scenario_hash_payload, validate_documents


VALUE_ACTIONS = {"select", "type"}
MUTATING_ACTIONS = {"click", "doubleClick", "drag", "rightClick", "select", "toggle", "type"}
ACT_ACTIONS = {*MUTATING_ACTIONS, "focus", "wait"}
DIRECT_ACT_ACTIONS = {"keyChord"}
SUPPORTED_ACTIONS = {*ACT_ACTIONS, *DIRECT_ACT_ACTIONS}
SCENARIO_ACTIONS = {*ACT_ACTIONS, "ensure"}
_KEY_CHORD_MODIFIERS = {"Alt", "Ctrl", "Meta", "Shift"}
_SENSITIVE_KEY_PARTS = ("password", "pin", "secret", "token", "api_key", "apikey")
_BRIDGE_POLICY_KEYS = {"review", "sensitive"}
_CLEANUP_SUCCESS_ALIAS_KEYS = ("notFoundOk", "notFoundIsSuccess", "reportsNotFoundAsSuccess")
_LIVE_PROPERTY_WAIT_TIMEOUT_SECONDS = 15.0
_LIVE_PROPERTY_WAIT_INTERVAL_SECONDS = 0.5
_MAX_LIVE_PROPERTY_WAIT_TIMEOUT_MS = 30_000
_OBSERVED_STATE_PROPERTY_KEYS = {
    "bounds",
    "checked",
    "currentIndex",
    "enabled",
    "focused",
    "rowCount",
    "value",
    "visible",
}
_OBSERVED_SECRET_VALUE_FIELDS = {"text", "value"}
_SENSITIVE_TARGET_CONTEXT_FIELDS = {"name", "role", "secretRef", "secret_ref", "testId"}
_SENSITIVE_TARGET_CONTEXT_PARTS = (*_SENSITIVE_KEY_PARTS, "key")
_ENV_FILE_KEY_PATTERN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_DEFAULT_LOG_TAIL_LINES = 200
_MAX_LOG_TAIL_LINES = 5000
_MAX_LOG_TAIL_BYTES = 1024 * 1024
_MAX_LOG_SOURCE_FILES = 100
_DETERMINISTIC_FIXTURE_PLANS: dict[str, dict[str, Any]] = {
    "focus username": {
        "goal": "focus username",
        "steps": [
            {
                "action": "focus",
                "target": "login.username",
                "reason": "Focus username input before login entry.",
                "postcondition": {
                    "target": "login.username",
                    "property": "focused",
                    "equals": True,
                },
            }
        ],
    }
}


class BridgeBackend:
    def __init__(self, client: BridgeClient) -> None:
        self._client = client
        self.actions: list[dict[str, Any]] = []

    def state(self) -> dict[str, Any]:
        return _run_async(self._client.state())

    def tree(self) -> dict[str, Any]:
        return _run_async(self._client.tree())

    def logs(self, *, tail_lines: int) -> dict[str, Any]:
        return _run_async(self._client.logs(tail_lines=tail_lines))

    def find(self, locator: dict[str, Any]) -> dict[str, Any]:
        return _run_async(self._client.find(locator))

    def property(self, locator: dict[str, Any], name: str) -> Any:
        return _run_async(self._client.property(locator, name))

    def click(self, locator: dict[str, Any]) -> dict[str, Any]:
        result = _run_async(self._client.click(locator))
        self._record({"action": "click", "target": _target_name(locator)})
        return result

    def right_click(self, locator: dict[str, Any]) -> dict[str, Any]:
        result = _run_async(self._client.right_click(locator))
        self._record({"action": "rightClick", "target": _target_name(locator)})
        return result

    def double_click(self, locator: dict[str, Any]) -> dict[str, Any]:
        result = _run_async(self._client.double_click(locator))
        self._record({"action": "doubleClick", "target": _target_name(locator)})
        return result

    def focus(self, locator: dict[str, Any]) -> dict[str, Any]:
        result = _run_async(self._client.focus(locator))
        self._record({"action": "focus", "target": _target_name(locator)})
        return result

    def type(
        self,
        locator: dict[str, Any],
        value: str,
        *,
        secret: bool = False,
        secret_ref: str | None = None,
    ) -> dict[str, Any]:
        result = _run_async(self._client.type(locator, value, secret=secret))
        entry: dict[str, Any] = {
            "action": "type",
            "target": _target_name(locator),
            "value": REDACTED_SECRET_MARKER if secret else value,
            "secret": secret,
        }
        if secret_ref is not None:
            entry["secretRef"] = secret_ref
        self._record(entry)
        return result

    def drag(
        self,
        locator: dict[str, Any],
        *,
        delta_x: int | float,
        delta_y: int | float = 0,
    ) -> dict[str, Any]:
        result = _run_async(self._client.drag(locator, delta_x=delta_x, delta_y=delta_y))
        self._record(
            {
                "action": "drag",
                "target": _target_name(locator),
                "deltaX": delta_x,
                "deltaY": delta_y,
            }
        )
        return result

    def toggle(self, locator: dict[str, Any]) -> dict[str, Any]:
        result = _run_async(self._client.toggle(locator))
        self._record({"action": "toggle", "target": _target_name(locator)})
        return result

    def key_chord(self, key: str, modifiers: list[str]) -> dict[str, Any]:
        result = _run_async(self._client.key_chord(key, modifiers))
        self._record({"action": "keyChord", "trigger": key, "modifiers": list(modifiers)})
        return result

    def select(self, locator: dict[str, Any], value: str) -> dict[str, Any]:
        result = _run_async(self._client.select(locator, value))
        self._record({"action": "select", "target": _target_name(locator), "value": value})
        return result

    def wait(self, condition: dict[str, Any]) -> dict[str, Any]:
        result = _run_async(self._client.wait(condition))
        self._record({"action": "wait", "condition": deepcopy(condition)})
        return result

    def wait_for_property(self, condition: dict[str, Any]) -> dict[str, Any]:
        """Poll a property with short RPCs so the GUI thread can process QML events."""

        target = condition.get("target")
        property_name = condition.get("property")
        if not isinstance(target, dict) or not isinstance(property_name, str) or "equals" not in condition:
            raise RunnerError("Malformed live wait condition", status=2)

        expected = condition["equals"]
        deadline = time.monotonic() + _live_condition_timeout_seconds(condition)
        while True:
            try:
                actual = self.property(target, property_name)
            except JsonRpcError as error:
                if error.code != ERROR_TARGET_NOT_FOUND:
                    raise
                # A removed QML item is semantically not visible; other missing-target
                # conditions remain unresolved so they cannot create false positives.
                actual = False if property_name == "visible" and expected is False else object()
            if actual == expected:
                self._record({"action": "wait", "condition": deepcopy(condition)})
                return {"matched": True}

            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise RunnerError("Live wait condition timed out", status=1)
            time.sleep(min(_LIVE_PROPERTY_WAIT_INTERVAL_SECONDS, remaining))

    def _record(self, action: dict[str, Any]) -> None:
        self.actions = [*self.actions, action]


class RunnerError(ValueError):
    def __init__(self, message: str, *, status: int = 1):
        super().__init__(message)
        self.status = status


def _restore_new_environment_keys(function):
    @wraps(function)
    def wrapped(*args, **kwargs):
        original_keys = set(os.environ)
        try:
            return function(*args, **kwargs)
        finally:
            for key in set(os.environ).difference(original_keys):
                os.environ.pop(key, None)

    return wrapped


def observe(
    *,
    automation_root: str | Path,
    fixture: str | Path | None = None,
    bridge_url: str | None = None,
    token_env: str | None = None,
    bridge_session_id: str | None = None,
    window_binding: str | None = None,
    output_dir: str | Path,
    backend: Any | None = None,
) -> dict[str, Any]:
    if backend is None:
        backend, proof_mode = _create_backend(
            automation_root=automation_root,
            fixture=fixture,
            bridge_url=bridge_url,
            token_env=token_env,
            bridge_session_id=bridge_session_id,
            window_binding=window_binding,
        )
    else:
        proof_mode = "fixture" if isinstance(backend, FixtureBridge) else "live"
    state = backend.state()
    tree = backend.tree()
    bundle = _create_bundle(automation_root, output_dir)
    state_path = bundle.write_sanitized_artifact("state.json", _sanitize(state))
    tree_path = bundle.write_sanitized_artifact("tree.json", _sanitize(tree))

    bundle.write_summary(
        scenario_id="observe",
        status="passed",
        proof_mode=proof_mode,
        sanitized_artifacts=[state_path, tree_path],
        restricted_artifacts=[],
        artifact_hashes={state_path: _sha256_file(state_path), tree_path: _sha256_file(tree_path)},
    )
    return {"runId": bundle.run_id, "summaryPath": str(bundle.summary_path)}


@_restore_new_environment_keys
def act(
    *,
    automation_root: str | Path,
    locators: str | Path,
    target: str | None,
    action: str,
    fixture: str | Path | None = None,
    bridge_url: str | None = None,
    token_env: str | None = None,
    bridge_session_id: str | None = None,
    window_binding: str | None = None,
    output_dir: str | Path,
    postcondition: str | Path | None = None,
    delta_x: int | float = 0,
    delta_y: int | float = 0,
    value: str | None = None,
    secret_ref: str | None = None,
    key: str | None = None,
    modifiers: list[str] | None = None,
    runtime_config: str | Path | None = None,
    backend: Any | None = None,
) -> dict[str, Any]:
    if action == "ensure":
        raise RunnerError("Action ensure is scenario-only and cannot be used by act", status=2)
    if action not in SUPPORTED_ACTIONS:
        raise JsonRpcError(
            ERROR_INVALID_REQUEST,
            f"Unsupported action: {action}",
            {"action": action},
        )
    if action == "keyChord" and fixture is not None:
        raise RunnerError("Action keyChord requires a live bridge", status=2)
    normalized_key, normalized_modifiers = _resolve_key_chord_input(action, key, modifiers)
    if action == "drag":
        _validate_drag_delta(delta_x, delta_y)
    if (action in MUTATING_ACTIONS or action in DIRECT_ACT_ACTIONS or action == "wait") and not postcondition:
        raise RunnerError("Mutating actions require --postcondition", status=2)
    if fixture is not None and runtime_config is not None and action not in VALUE_ACTIONS:
        raise RunnerError("--runtime-config for non-value actions requires live act", status=2)
    runtime_config_doc: dict[str, Any] = {}
    if runtime_config is not None:
        loaded_runtime_config = load_runtime_config(automation_root, runtime_config)
        _load_runtime_env_file(automation_root, loaded_runtime_config.raw)
        runtime_config_doc = loaded_runtime_config.raw
    resolved_value = _resolve_value_action_input(
        automation_root=automation_root,
        action=action,
        value=value,
        secret_ref=secret_ref,
        runtime_config=runtime_config,
    )

    locator_set = load_locators(automation_root, locators)
    locator = None
    if action not in DIRECT_ACT_ACTIONS:
        if not target:
            raise RunnerError(f"Action {action} requires --target", status=2)
        locator = _locator_for_target(locator_set.raw, target)
    condition = _load_postcondition(automation_root, locator_set.raw, postcondition)
    _resolve_path_under_root(automation_root, output_dir, must_exist=False)
    if fixture is None:
        require_live_run_config(
            automation_root=automation_root,
            runtime_config=runtime_config_doc,
            runtime_config_path=runtime_config or "config/runtime.yaml",
            scenario={},
            bridge_url=bridge_url,
            token_env=token_env,
            bridge_session_id=bridge_session_id,
            window_binding=window_binding,
        )
    if backend is None:
        backend, proof_mode = _create_backend(
            automation_root=automation_root,
            fixture=fixture,
            bridge_url=bridge_url,
            token_env=token_env,
            bridge_session_id=bridge_session_id,
            window_binding=window_binding,
        )
        _preflight_configured_log_sources(automation_root, runtime_config_doc)
    else:
        proof_mode = "fixture" if isinstance(backend, FixtureBridge) else "live"
    action_start = len(backend.actions)

    action_result: Any = None
    action_entry: dict[str, Any] | None = None
    if action == "keyChord":
        action_result = backend.key_chord(normalized_key, normalized_modifiers)
        if backend.actions:
            action_entry = backend.actions[-1]
    elif action == "wait":
        if condition is None:
            raise RunnerError("Wait action requires --postcondition", status=2)
        if isinstance(backend, BridgeBackend):
            _wait_for_live_condition(backend, condition)
        else:
            backend.wait(condition)
    else:
        assert locator is not None
        backend.find(locator)
        action_result = _dispatch(
            backend,
            action,
            locator,
            delta_x=delta_x,
            delta_y=delta_y,
            value=resolved_value["value"],
            secret=resolved_value["secret"],
            secret_ref=resolved_value["secret_ref"],
        )
        if backend.actions:
            action_entry = backend.actions[-1]
    if condition is not None and action != "wait":
        if isinstance(backend, BridgeBackend):
            _verify_postcondition(backend, {}, condition, backend.actions)
        else:
            backend.wait(condition)

    bundle = _create_bundle(automation_root, output_dir)
    feedback_paths: list[Path] = []
    if (
        isinstance(backend, BridgeBackend)
        and (action in MUTATING_ACTIONS or action in DIRECT_ACT_ACTIONS)
        and action_entry is not None
    ):
        relative_path = _live_feedback_relative_path(0, action)
        action_entry["evidencePaths"] = [
            *list(action_entry.get("evidencePaths", [])),
            f"sanitized/{relative_path.as_posix()}",
        ]
        feedback_paths.append(
            bundle.write_sanitized_artifact(
                relative_path,
                _live_feedback_payload(
                    automation_root=automation_root,
                    backend=backend,
                    runtime_config=runtime_config_doc,
                    action_entry=action_entry,
                    action_result=action_result,
                    step={"action": action, "target": target, "postcondition": condition},
                ),
            )
        )
    state_path = bundle.write_sanitized_artifact("state.json", _sanitize(backend.state()))
    artifact_hashes = {path: _sha256_file(path) for path in [state_path, *feedback_paths]}
    write_trace(
        bundle.trace_path,
        run_id=bundle.run_id,
        scenario_id="act",
        status="passed",
        proof_mode=proof_mode,
        entries=backend.actions[action_start:],
        artifact_hashes=artifact_hashes,
        evidence_root=bundle.root,
    )
    bundle.write_summary(
        scenario_id="act",
        status="passed",
        proof_mode=proof_mode,
        sanitized_artifacts=[state_path, *feedback_paths],
        restricted_artifacts=[],
        artifact_hashes=artifact_hashes,
    )
    return {"runId": bundle.run_id, "tracePath": str(bundle.trace_path)}


def explore(
    *,
    automation_root: str | Path,
    goal: str,
    locators: str | Path,
    fixture: str | Path,
    output_dir: str | Path,
) -> dict[str, Any]:
    plan = _deterministic_fixture_plan(goal)
    steps = _planned_steps(plan)
    if len(steps) != 1:
        raise RunnerError("Explore requires exactly one unambiguous next action", status=2)

    locator_set = load_locators(automation_root, locators)
    fixture_doc = _load_fixture_document(automation_root, fixture)
    normalized_fixture = _normalize_fixture(fixture_doc)
    backend = FixtureBridge(normalized_fixture)
    observed = _fixture_observation(backend)
    entries: list[dict[str, Any]] = []
    entries.append(_observe_entry(backend, observed))

    step = steps[0]
    _validate_executable_step(step)
    locator = _locator_for_target(locator_set.raw, str(step["target"]))
    before = len(backend.actions)
    backend.find(locator)
    _dispatch(backend, str(step["action"]), locator)
    _refresh_fixture_observation(observed, backend)
    _append_action_entries(entries, backend.actions[before:], step)
    entries.append(_observe_entry(backend, observed))

    postcondition = _postcondition_from_step(step, locator_set.raw)
    if postcondition is None:
        raise RunnerError("Planned action requires postcondition", status=2)
    _verify_postcondition(backend, observed, postcondition, entries)

    bundle = _create_bundle(automation_root, output_dir)
    state_path = bundle.write_sanitized_artifact("state.json", _sanitize(_proof_state(backend, observed)))
    digest = _sha256_file(state_path)
    scenario_id = f"generated:{goal}"
    write_trace(
        bundle.trace_path,
        run_id=bundle.run_id,
        scenario_id=scenario_id,
        status="passed",
        proof_mode="fixture",
        entries=entries,
        artifact_hashes={state_path: digest},
        evidence_root=bundle.root,
    )
    bundle.write_summary(
        scenario_id=scenario_id,
        status="passed",
        proof_mode="fixture",
        sanitized_artifacts=[state_path],
        restricted_artifacts=[],
        artifact_hashes={state_path: digest},
    )
    return {"runId": bundle.run_id, "tracePath": str(bundle.trace_path)}


@_restore_new_environment_keys
def run(
    *,
    automation_root: str | Path,
    scenario: str | Path,
    locators: str | Path,
    runtime_config: str | Path,
    fixture: str | Path | None = None,
    bridge_url: str | None = None,
    token_env: str | None = None,
    bridge_session_id: str | None = None,
    window_binding: str | None = None,
    output_dir: str | Path,
    proof_mode: str = "fixture",
    allow_generated_fixture: bool = False,
) -> dict[str, Any]:
    if proof_mode not in {"fixture", "live"}:
        raise RunnerError(f"Unsupported proof mode: {proof_mode}", status=2)

    scenario_doc = load_scenario(automation_root, scenario)
    locator_set = load_locators(automation_root, locators)
    runtime_doc = load_runtime_config(automation_root, runtime_config)
    _load_runtime_env_file(automation_root, runtime_doc.raw)
    runtime_bridge = _runtime_bridge_defaults(runtime_doc.raw) if fixture is None else {}
    bridge_url = bridge_url or runtime_bridge.get("bridge_url")
    token_env = token_env or runtime_bridge.get("token_env")
    bridge_session_id = bridge_session_id or runtime_bridge.get("bridge_session_id")
    window_binding = window_binding or runtime_bridge.get("window_binding")
    validate_documents(scenario_doc, locator_set, runtime_doc)
    try:
        generated_test_data = create_generated_test_data(scenario_doc.raw, execution_id=uuid.uuid4().hex)
        execution_scenario = expand_test_data_templates(scenario_doc.raw, generated_test_data)
        execution_locators = expand_test_data_templates(locator_set.raw, generated_test_data)
    except GeneratedDataError as error:
        raise RunnerError(str(error), status=2) from error
    if allow_generated_fixture and (proof_mode != "fixture" or fixture is None):
        raise RunnerError("--allow-generated-fixture requires a fixture backend", status=2)
    if _review_state(scenario_doc.metadata) != "reviewed" and not allow_generated_fixture:
        raise RunnerError("Regression run requires reviewed scenario", status=2)
    if proof_mode == "live":
        _reject_live_cleanup_without_bridge_action(scenario_doc.raw)
        require_live_run_config(
            automation_root=automation_root,
            runtime_config=runtime_doc.raw,
            runtime_config_path=runtime_config,
            scenario=scenario_doc.raw,
            bridge_url=bridge_url,
            token_env=token_env,
            bridge_session_id=bridge_session_id,
            window_binding=window_binding,
        )
        _preflight_configured_log_sources(automation_root, runtime_doc.raw)

    _resolve_path_under_root(automation_root, output_dir, must_exist=False)

    backend, backend_proof_mode = _create_backend(
        automation_root=automation_root,
        fixture=fixture,
        bridge_url=bridge_url,
        token_env=token_env,
        bridge_session_id=bridge_session_id,
        window_binding=window_binding,
        generated_test_data=generated_test_data,
    )
    if backend_proof_mode != proof_mode:
        raise RunnerError(f"--proof-mode {proof_mode} does not match selected {backend_proof_mode} backend", status=2)
    bundle = _create_bundle(automation_root, output_dir) if proof_mode == "live" else None
    observed = _fixture_observation(backend) if backend_proof_mode == "fixture" else {}
    entries: list[dict[str, Any]] = []
    live_feedbacks: list[tuple[Path, dict[str, Any]]] = []
    scenario_id = _scenario_id(scenario_doc.raw)
    try:
        for step_index, step in enumerate(_sequence(execution_scenario.get("steps"))):
            if not isinstance(step, dict):
                continue
            _execute_scenario_step(
                backend,
                observed,
                execution_locators,
                step,
                entries,
                runtime_doc.raw,
                generated_test_data,
                automation_root=automation_root,
                step_index=step_index,
                live_feedbacks=live_feedbacks,
            )
        for step in _sequence(execution_scenario.get("cleanup")):
            if not isinstance(step, dict):
                continue
            _execute_cleanup_step(backend, observed, execution_locators, step, entries)
        _execute_final_assertions(backend, observed, execution_locators, execution_scenario, entries)
    except Exception as error:
        if bundle is not None:
            _write_run_artifacts(
                bundle=bundle,
                backend=backend,
                observed=observed,
                scenario_doc=scenario_doc.raw,
                locator_doc=locator_set.raw,
                scenario_id=scenario_id,
                proof_mode=proof_mode,
                entries=entries,
                live_feedbacks=live_feedbacks,
                status="failed",
                error=error,
            )
        raise

    if bundle is None:
        bundle = _create_bundle(automation_root, output_dir)
    return _write_run_artifacts(
        bundle=bundle,
        backend=backend,
        observed=observed,
        scenario_doc=scenario_doc.raw,
        locator_doc=locator_set.raw,
        scenario_id=scenario_id,
        proof_mode=proof_mode,
        entries=entries,
        live_feedbacks=live_feedbacks,
        status="passed",
    )


def _write_run_artifacts(
    *,
    bundle: EvidenceBundle,
    backend: Any,
    observed: dict[str, Any],
    scenario_doc: dict[str, Any],
    locator_doc: dict[str, Any],
    scenario_id: str,
    proof_mode: str,
    entries: list[dict[str, Any]],
    live_feedbacks: list[tuple[Path, dict[str, Any]]],
    status: str,
    error: Exception | None = None,
) -> dict[str, Any]:
    """Persist a complete run bundle for both successful and failed executions."""

    feedback_paths = [
        bundle.write_sanitized_artifact(relative_path, feedback)
        for relative_path, feedback in live_feedbacks
    ]
    state_path = bundle.write_sanitized_artifact("state.json", _sanitize(_proof_state(backend, observed)))
    artifact_hashes = {path: _sha256_file(path) for path in [state_path, *feedback_paths]}
    release_ready = proof_mode == "live" and status == "passed"
    write_trace(
        bundle.trace_path,
        run_id=bundle.run_id,
        scenario_id=scenario_id,
        status=status,
        proof_mode=proof_mode,
        entries=entries,
        artifact_hashes=artifact_hashes,
        evidence_root=bundle.root,
    )
    result_path = bundle.root / "result.json"
    result = {
        "apiVersion": "runtime-validation-runner-v3/v1",
        "kind": "RunResult",
        "runId": bundle.run_id,
        "scenarioId": scenario_id,
        "status": status,
        "executionStatus": status,
        "proofMode": proof_mode,
        "releaseReady": release_ready,
        "scenarioHash": _canonical_digest(_scenario_hash_payload(scenario_doc)),
        "locatorHash": _canonical_digest(locator_doc),
    }
    if error is not None:
        result["error"] = _sanitize_log_payload(str(error))
    result_path.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    bundle.write_summary(
        scenario_id=scenario_id,
        status=status,
        proof_mode=proof_mode,
        sanitized_artifacts=[state_path, *feedback_paths],
        restricted_artifacts=[],
        artifact_hashes=artifact_hashes,
    )
    return {
        "runId": bundle.run_id,
        "tracePath": str(bundle.trace_path),
        "resultPath": str(result_path),
    }


def print_runner_error(error: Exception, *, as_json: bool, command: str) -> int:
    if isinstance(error, (RunnerError, ConfigPreflightError)):
        status = error.status
        message = str(error)
    elif isinstance(error, JsonRpcError):
        status = 1
        message = error.message
    elif isinstance(error, (LoadError, ValidationError)):
        status = 1
        message = str(error)
    else:
        status = 1
        message = str(error)

    if as_json:
        payload: dict[str, Any] = {"ok": False, "command": command, "error": message}
        if isinstance(error, ConfigPreflightError):
            payload.update(error.result.as_dict())
        if isinstance(error, JsonRpcError):
            payload["code"] = error.code
            if error.data is not None:
                payload["data"] = _sanitize_error_data(error.data)
        print(json.dumps(payload))
    else:
        print(f"{command} failed: {message}", file=sys.stderr)
    return status


def _dispatch(
    backend: Any,
    action: str,
    locator: dict[str, Any],
    *,
    delta_x: int | float = 0,
    delta_y: int | float = 0,
    value: str | None = None,
    secret: bool = False,
    secret_ref: str | None = None,
) -> Any:
    if action == "click":
        return backend.click(locator)
    elif action == "rightClick":
        return backend.right_click(locator)
    elif action == "doubleClick":
        return backend.double_click(locator)
    elif action == "drag":
        return backend.drag(locator, delta_x=delta_x, delta_y=delta_y)
    elif action == "focus":
        return backend.focus(locator)
    elif action == "type":
        if value is None:
            raise RunnerError("Action type requires --value or --secret-ref", status=2)
        return backend.type(locator, value, secret=secret, secret_ref=secret_ref)
    elif action == "select":
        if value is None:
            raise RunnerError("Action select requires --value", status=2)
        return backend.select(locator, value)
    elif action == "toggle":
        return backend.toggle(locator)
    else:
        raise JsonRpcError(ERROR_INVALID_REQUEST, f"Unsupported action: {action}", {"action": action})


def _validate_drag_delta(delta_x: Any, delta_y: Any) -> None:
    """Reject non-finite and no-op drag vectors before backend dispatch."""

    for key, value in (("deltaX", delta_x), ("deltaY", delta_y)):
        if isinstance(value, bool) or not isinstance(value, int | float) or not math.isfinite(value):
            raise RunnerError(f"Action drag {key} must be a finite number", status=2)
    if delta_x == 0 and delta_y == 0:
        raise RunnerError("Action drag requires a non-zero delta", status=2)


def _resolve_key_chord_input(
    action: str,
    key: str | None,
    modifiers: list[str] | None,
) -> tuple[str, list[str]]:
    normalized_modifiers = list(modifiers or [])
    if action != "keyChord":
        if key is not None or normalized_modifiers:
            raise RunnerError("--key and --modifier apply only to keyChord", status=2)
        return "", []
    if not isinstance(key, str) or not key or key != key.strip():
        raise RunnerError("Action keyChord requires a non-empty canonical --key", status=2)
    if len(normalized_modifiers) != len(set(normalized_modifiers)):
        raise RunnerError("Action keyChord modifiers must be unique", status=2)
    invalid_modifiers = [value for value in normalized_modifiers if value not in _KEY_CHORD_MODIFIERS]
    if invalid_modifiers:
        raise RunnerError(
            f"Action keyChord has unsupported modifier: {invalid_modifiers[0]}",
            status=2,
        )
    return key, normalized_modifiers


def _resolve_value_action_input(
    *,
    automation_root: str | Path,
    action: str,
    value: str | None,
    secret_ref: str | None,
    runtime_config: str | Path | None,
) -> dict[str, Any]:
    if action not in VALUE_ACTIONS:
        if value is not None or secret_ref is not None:
            raise RunnerError("--value and --secret-ref apply only to type/select actions", status=2)
        return {"value": None, "secret": False, "secret_ref": None}
    if value is not None and secret_ref is not None:
        raise RunnerError("--value and --secret-ref are mutually exclusive", status=2)
    if action == "select" and secret_ref is not None:
        raise RunnerError("Action select does not support --secret-ref", status=2)
    if value is not None:
        return {"value": value, "secret": False, "secret_ref": None}
    if secret_ref is not None:
        if runtime_config is None:
            raise RunnerError("--secret-ref requires --runtime-config", status=2)
        runtime_doc = load_runtime_config(automation_root, runtime_config)
        _load_runtime_env_file(automation_root, runtime_doc.raw)
        return {
            "value": _runtime_secret_value(runtime_doc.raw, secret_ref),
            "secret": True,
            "secret_ref": secret_ref,
        }
    raise RunnerError(f"Action {action} requires --value or --secret-ref", status=2)


def _resolve_step_value(
    step: dict[str, Any], runtime_config: dict[str, Any], generated_test_data: dict[str, str]
) -> dict[str, Any]:
    action = step.get("action")
    if action not in VALUE_ACTIONS:
        return {"value": None, "secret": False, "secret_ref": None}
    value = step.get("value")
    if isinstance(value, dict) and isinstance(value.get("secretRef"), str) and value["secretRef"]:
        secret_ref = str(value["secretRef"])
        return {
            "value": _runtime_secret_value(runtime_config, secret_ref),
            "secret": True,
            "secret_ref": secret_ref,
        }
    if isinstance(value, dict) and isinstance(value.get("generatedRef"), str) and value["generatedRef"]:
        generated_ref = str(value["generatedRef"])
        generated_value = generated_test_data.get(generated_ref)
        if generated_value is None:
            raise RunnerError(f"Unknown generated test data reference: {generated_ref}", status=2)
        return {"value": generated_value, "secret": False, "secret_ref": None}
    if isinstance(value, str):
        return {"value": value, "secret": False, "secret_ref": None}
    raise RunnerError(f"Action {action} requires string value or value.secretRef", status=2)


def _runtime_secret_value(runtime_config: dict[str, Any], secret_ref: str) -> str:
    return require_secret_ref(
        automation_root=".",
        runtime_config=runtime_config,
        secret_ref=secret_ref,
    )


def _load_runtime_env_file(automation_root: str | Path, runtime_config: dict[str, Any]) -> None:
    env_file = runtime_config.get("envFile")
    if env_file in (None, False, ""):
        return
    if not isinstance(env_file, str):
        raise RunnerError("Runtime config envFile must be a string", status=2)
    path = _resolve_path_under_root(automation_root, env_file, must_exist=False)
    if not path.is_file():
        return
    try:
        lines = path.read_text(encoding="utf-8-sig").splitlines()
    except OSError as error:
        raise RunnerError(f"Could not read runtime env file: {Path(env_file).as_posix()}") from error
    for line_number, raw_line in enumerate(lines, start=1):
        parsed = _parse_env_file_line(raw_line)
        if parsed is None:
            continue
        key, value = parsed
        if not _ENV_FILE_KEY_PATTERN.match(key):
            raise RunnerError(f"Invalid env key in {env_file}:{line_number}", status=2)
        os.environ.setdefault(key, value)


def _parse_env_file_line(raw_line: str) -> tuple[str, str] | None:
    line = raw_line.strip()
    if not line or line.startswith("#"):
        return None
    if line.startswith("export "):
        line = line[len("export ") :].lstrip()
    if "=" not in line:
        return None
    key, value = line.split("=", 1)
    key = key.strip()
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
        value = value[1:-1]
    return key, value


def _runtime_bridge_defaults(runtime_config: dict[str, Any]) -> dict[str, str]:
    bridge = _mapping(runtime_config.get("bridge"))
    defaults: dict[str, str] = {}
    values = {
        "bridge_url": bridge.get("url"),
        "token_env": bridge.get("tokenEnv"),
        "bridge_session_id": bridge.get("bridgeSessionId"),
        "window_binding": bridge.get("windowBinding"),
    }
    for key, value in values.items():
        if isinstance(value, str) and value:
            defaults[key] = value
    return defaults


def _deterministic_fixture_plan(goal: str) -> dict[str, Any]:
    plan = _DETERMINISTIC_FIXTURE_PLANS.get(goal)
    if plan is None:
        raise RunnerError("Ambiguous next action", status=2)
    return deepcopy(plan)


def _planned_steps(plan: dict[str, Any]) -> list[dict[str, Any]]:
    steps = plan.get("steps")
    if not isinstance(steps, list):
        raise RunnerError("Planner returned malformed steps", status=2)
    return [step for step in steps if isinstance(step, dict)]


def _validate_executable_step(step: dict[str, Any]) -> None:
    action = step.get("action")
    target = step.get("target")
    if not isinstance(action, str) or not isinstance(target, str):
        raise RunnerError("Step requires action and target", status=2)
    if action not in SCENARIO_ACTIONS:
        raise JsonRpcError(ERROR_INVALID_REQUEST, f"Unsupported action: {action}", {"action": action})
    if action in MUTATING_ACTIONS and not isinstance(step.get("postcondition"), dict):
        raise RunnerError("Mutating actions require postcondition", status=2)
    if action in VALUE_ACTIONS and "value" not in step:
        raise RunnerError(f"Action {action} requires value", status=2)
    if action == "drag":
        if "deltaX" not in step or "deltaY" not in step:
            raise RunnerError("Action drag requires deltaX and deltaY", status=2)
        _validate_drag_delta(step["deltaX"], step["deltaY"])


def _execute_scenario_step(
    backend: Any,
    observed: dict[str, Any],
    locators: dict[str, Any],
    step: dict[str, Any],
    entries: list[dict[str, Any]],
    runtime_config: dict[str, Any] | None = None,
    generated_test_data: dict[str, str] | None = None,
    *,
    automation_root: str | Path | None = None,
    step_index: int = 0,
    live_feedbacks: list[tuple[Path, dict[str, Any]]] | None = None,
) -> None:
    _validate_executable_step(step)
    action = str(step["action"])
    if action == "ensure":
        _execute_ensure_step(
            backend,
            observed,
            locators,
            step,
            entries,
            runtime_config=runtime_config,
            generated_test_data=generated_test_data,
            automation_root=automation_root,
            step_index=step_index,
            live_feedbacks=live_feedbacks,
        )
        return

    locator = _locator_for_target(locators, str(step["target"]))
    resolved_value = _resolve_step_value(step, runtime_config or {}, generated_test_data or {})
    before = len(backend.actions)
    action_result: Any = None
    if action == "wait":
        condition = _wait_condition_from_step(step, locators)
        if isinstance(backend, BridgeBackend):
            _wait_for_live_condition(backend, condition)
        else:
            backend.wait(condition)
    else:
        backend.find(locator)
        action_result = _dispatch(
            backend,
            action,
            locator,
            delta_x=step.get("deltaX", 0),
            delta_y=step.get("deltaY", 0),
            value=resolved_value["value"],
            secret=resolved_value["secret"],
            secret_ref=resolved_value["secret_ref"],
        )
    if isinstance(backend, FixtureBridge):
        _refresh_fixture_observation(observed, backend)
    action_entry_index = len(entries)
    new_actions = backend.actions[before:]
    _append_action_entries(entries, new_actions, step)
    postcondition = None if action == "wait" else _postcondition_from_step(step, locators)
    if (
        isinstance(backend, BridgeBackend)
        and str(step["action"]) in MUTATING_ACTIONS
        and new_actions
        and automation_root is not None
        and live_feedbacks is not None
    ):
        relative_path = _live_feedback_relative_path(step_index, str(step["action"]))
        action_entry = entries[action_entry_index]
        action_entry["evidencePaths"] = [
            *list(action_entry.get("evidencePaths", [])),
            f"sanitized/{relative_path.as_posix()}",
        ]
        live_feedbacks.append(
            (
                relative_path,
                _live_feedback_payload(
                    automation_root=automation_root,
                    backend=backend,
                    runtime_config=runtime_config or {},
                    action_entry=action_entry,
                    action_result=action_result,
                    step=step,
                ),
            )
        )
    if postcondition is not None:
        _verify_postcondition(backend, observed, postcondition, entries)


def _execute_ensure_step(
    backend: Any,
    observed: dict[str, Any],
    locators: dict[str, Any],
    step: dict[str, Any],
    entries: list[dict[str, Any]],
    *,
    runtime_config: dict[str, Any] | None,
    generated_test_data: dict[str, str] | None,
    automation_root: str | Path | None,
    step_index: int,
    live_feedbacks: list[tuple[Path, dict[str, Any]]] | None,
) -> None:
    """Ensure a condition without toggling an already-satisfied UI surface."""

    condition = _condition_from_mapping(step, locators)
    property_name = str(condition["property"])
    expected = condition.get("equals")
    if isinstance(backend, FixtureBridge):
        actual = backend.property_for_assertion(condition["target"], property_name)
    else:
        try:
            actual = backend.property(condition["target"], property_name)
        except JsonRpcError as error:
            if error.code != ERROR_TARGET_NOT_FOUND or property_name != "visible" or expected is not True:
                raise
            actual = False

    trace_condition = {
        "target": str(step["target"]),
        "property": property_name,
        "equals": expected,
    }
    if actual == expected:
        entries.append({"action": "ensure", "condition": trace_condition, "satisfied": True})
        return

    when_false = step.get("whenFalse")
    if not isinstance(when_false, dict):
        raise RunnerError("Ensure step requires whenFalse", status=2)
    branch_step = {
        "action": when_false.get("action"),
        "target": when_false.get("target"),
        "postcondition": {
            "target": str(step["target"]),
            "property": property_name,
            "equals": expected,
        },
    }
    entries.append(
        {
            "action": "ensure",
            "condition": trace_condition,
            "satisfied": False,
            "whenFalse": {"action": branch_step["action"], "target": branch_step["target"]},
        }
    )
    _execute_scenario_step(
        backend,
        observed,
        locators,
        branch_step,
        entries,
        runtime_config=runtime_config,
        generated_test_data=generated_test_data,
        automation_root=automation_root,
        step_index=step_index,
        live_feedbacks=live_feedbacks,
    )


def _live_feedback_relative_path(step_index: int, action: str) -> Path:
    return Path("live-feedback") / f"step-{step_index:03d}-{_safe_artifact_name(action)}.json"


def _live_feedback_payload(
    *,
    automation_root: str | Path,
    backend: BridgeBackend,
    runtime_config: dict[str, Any],
    action_entry: dict[str, Any],
    action_result: Any,
    step: dict[str, Any],
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "action": _sanitize_log_payload(action_entry),
        "actionResult": _sanitize_log_payload(action_result, field_name="actionResult"),
        "postActionState": _sanitize_log_payload(backend.state()),
        "postActionTree": _sanitize_log_payload(backend.tree()),
    }
    postcondition = step.get("postcondition")
    if isinstance(postcondition, dict):
        payload["postcondition"] = _sanitize_log_payload(postcondition)

    log_tail = _collect_configured_log_tail(
        automation_root=automation_root,
        backend=backend,
        runtime_config=runtime_config,
    )
    if log_tail["sources"]:
        payload["logTail"] = log_tail
    return payload


def _collect_configured_log_tail(
    *,
    automation_root: str | Path,
    backend: BridgeBackend,
    runtime_config: dict[str, Any],
) -> dict[str, Any]:
    logs_config = _runtime_logs_config(runtime_config)
    tail_lines = _runtime_log_tail_lines(logs_config)
    log_root = _runtime_log_root(automation_root, logs_config)
    sources: list[dict[str, Any]] = []
    for index, source in enumerate(_sequence(logs_config.get("sources"))):
        if not isinstance(source, dict):
            continue
        name = str(source.get("name") or f"source-{index}")
        if isinstance(source.get("path"), str):
            path = _resolve_log_path(log_root, source["path"], must_exist=True)
            sources.append(
                {
                    "name": name,
                    "kind": "path",
                    "root": _log_root_label(logs_config),
                    "path": _relative_to_root(log_root, path),
                    "lines": _read_redacted_tail_lines(path, tail_lines),
                }
            )
        elif isinstance(source.get("pathEnv"), str):
            path_value = _runtime_env_value(source["pathEnv"], f"log source {name} pathEnv")
            path = _resolve_log_path(log_root, path_value, must_exist=True)
            sources.append(
                {
                    "name": name,
                    "kind": "path",
                    "root": _log_root_label(logs_config),
                    "pathEnv": source["pathEnv"],
                    "path": _relative_to_root(log_root, path),
                    "lines": _read_redacted_tail_lines(path, tail_lines),
                }
            )
        elif isinstance(source.get("glob"), str):
            matched_paths = _resolve_log_glob(log_root, source["glob"])
            sources.append(
                {
                    "name": name,
                    "kind": "glob",
                    "root": _log_root_label(logs_config),
                    "glob": source["glob"],
                    "files": [
                        {
                            "path": _relative_to_root(log_root, path),
                            "lines": _read_redacted_tail_lines(path, tail_lines),
                        }
                        for path in matched_paths
                    ],
                }
            )
        elif isinstance(source.get("globEnv"), str):
            glob_value = _runtime_env_value(source["globEnv"], f"log source {name} globEnv")
            matched_paths = _resolve_log_glob(log_root, glob_value)
            sources.append(
                {
                    "name": name,
                    "kind": "glob",
                    "root": _log_root_label(logs_config),
                    "globEnv": source["globEnv"],
                    "glob": glob_value,
                    "files": [
                        {
                            "path": _relative_to_root(log_root, path),
                            "lines": _read_redacted_tail_lines(path, tail_lines),
                        }
                        for path in matched_paths
                    ],
                }
            )
        elif source.get("bridge") is True:
            bridge_logs = backend.logs(tail_lines=tail_lines)
            sources.append(
                {
                    "name": name,
                    "kind": "bridge",
                    **_sanitize_log_payload(bridge_logs),
                }
            )
    return {"tailLines": tail_lines, "sources": sources}


def _preflight_configured_log_sources(
    automation_root: str | Path,
    runtime_config: dict[str, Any],
) -> None:
    logs_config = _runtime_logs_config(runtime_config)
    sources = _sequence(logs_config.get("sources"))
    if not sources:
        return
    log_root = _runtime_log_root(automation_root, logs_config)
    for index, source in enumerate(sources):
        if not isinstance(source, dict):
            continue
        name = str(source.get("name") or f"source-{index}")
        paths: list[Path] = []
        if isinstance(source.get("path"), str):
            paths = [_resolve_log_path(log_root, source["path"], must_exist=True)]
        elif isinstance(source.get("pathEnv"), str):
            path_value = _runtime_env_value(source["pathEnv"], f"log source {name} pathEnv")
            paths = [_resolve_log_path(log_root, path_value, must_exist=True)]
        elif isinstance(source.get("glob"), str):
            paths = _resolve_log_glob(log_root, source["glob"])
        elif isinstance(source.get("globEnv"), str):
            glob_value = _runtime_env_value(source["globEnv"], f"log source {name} globEnv")
            paths = _resolve_log_glob(log_root, glob_value)
        for path in paths:
            try:
                with path.open("rb") as stream:
                    stream.read(1)
            except OSError as error:
                raise RunnerError(f"Could not read configured log source: {path.name}") from error


def _runtime_log_root(automation_root: str | Path, logs_config: dict[str, Any]) -> Path:
    root_value = logs_config.get("root")
    root_env = logs_config.get("rootEnv")
    if isinstance(root_env, str) and root_env:
        root_value = _runtime_env_value(root_env, "runtime log rootEnv")
    if isinstance(root_value, str) and root_value:
        requested = Path(root_value)
        root = requested.resolve() if requested.is_absolute() else (Path(automation_root).resolve() / requested).resolve()
    else:
        root = Path(automation_root).resolve()
    if not root.is_dir():
        raise RunnerError(f"Configured log root is not a directory: {_log_root_label(logs_config)}", status=1)
    return root


def _log_root_label(logs_config: dict[str, Any]) -> str:
    root_env = logs_config.get("rootEnv")
    if isinstance(root_env, str) and root_env:
        return f"env:{root_env}"
    root = logs_config.get("root")
    if isinstance(root, str) and root:
        return "runtime-config:evidence.logs.root"
    return "automation-root"


def _runtime_env_value(env_name: str, label: str) -> str:
    if not _ENV_FILE_KEY_PATTERN.match(env_name):
        raise RunnerError(f"Invalid env name for {label}: {env_name}", status=2)
    value = os.environ.get(env_name)
    if value is None or value == "":
        raise RunnerError(f"Environment variable for {label} is not set: {env_name}", status=2)
    return value


def _runtime_logs_config(runtime_config: dict[str, Any]) -> dict[str, Any]:
    return _mapping(_mapping(runtime_config.get("evidence")).get("logs"))


def _runtime_log_tail_lines(logs_config: dict[str, Any]) -> int:
    raw_value = logs_config.get("tailLines", _DEFAULT_LOG_TAIL_LINES)
    try:
        value = int(raw_value)
    except (TypeError, ValueError):
        return _DEFAULT_LOG_TAIL_LINES
    return min(max(value, 1), _MAX_LOG_TAIL_LINES)


def _resolve_log_path(log_root: str | Path, path: str, *, must_exist: bool) -> Path:
    requested = Path(path)
    if requested.is_absolute() or any(part == ".." for part in requested.parts):
        raise LoadError(f"Path escapes configured log root: {requested.as_posix()}")
    root = Path(log_root).resolve()
    target = (root / requested).resolve()
    if not target.is_relative_to(root):
        raise LoadError(f"Path escapes configured log root: {requested.as_posix()}")
    if must_exist and not target.is_file():
        raise LoadError(f"File not found: {requested.as_posix()}")
    return target


def _resolve_log_glob(log_root: str | Path, pattern: str) -> list[Path]:
    requested = Path(pattern)
    if requested.is_absolute() or any(part == ".." for part in requested.parts):
        raise LoadError(f"Path escapes configured log root: {requested.as_posix()}")
    root = Path(log_root).resolve()
    safe_matches: list[Path] = []
    for path in root.glob(pattern):
        if not path.is_file():
            continue
        resolved = path.resolve()
        if not resolved.is_relative_to(root):
            continue
        safe_matches.append(resolved)
        if len(safe_matches) > _MAX_LOG_SOURCE_FILES:
            raise RunnerError(
                f"Configured log glob matched too many files (maximum {_MAX_LOG_SOURCE_FILES}): {pattern}",
                status=1,
            )
    return sorted(safe_matches)


def _read_redacted_tail_lines(path: Path, tail_lines: int) -> list[str]:
    try:
        with path.open("rb") as stream:
            stream.seek(0, os.SEEK_END)
            end_offset = stream.tell()
            read_size = min(end_offset, _MAX_LOG_TAIL_BYTES)
            stream.seek(end_offset - read_size)
            content = stream.read(read_size)
    except OSError as error:
        raise RunnerError(f"Could not read configured log source: {path.name}") from error
    lines = content.decode("utf-8", errors="ignore").splitlines()
    return [_redact_inline_secrets(line) for line in lines[-tail_lines:]]


def _sanitize_log_payload(value: Any, *, field_name: str = "") -> Any:
    if not field_name:
        return sanitize_artifact(value, redact_common_fields=True)
    return sanitize_artifact({field_name: value}, redact_common_fields=True)[field_name]


def _redact_inline_secret_values(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(key): _redact_inline_secret_values(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_redact_inline_secret_values(item) for item in value]
    if isinstance(value, str):
        return _redact_inline_secrets(value)
    return value


def _redact_inline_secrets(value: str) -> str:
    return redact_inline_text(value)


def _relative_to_root(automation_root: str | Path, path: Path) -> str:
    return path.resolve().relative_to(Path(automation_root).resolve()).as_posix()


def _safe_artifact_name(value: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]+", "-", value).strip("-") or "action"


def _execute_cleanup_step(
    backend: Any,
    observed: dict[str, Any],
    locators: dict[str, Any],
    step: dict[str, Any],
    entries: list[dict[str, Any]],
) -> None:
    if step.get("action") != "delete_if_exists":
        return
    target = step.get("target")
    if not isinstance(target, str):
        raise RunnerError("cleanup delete_if_exists requires target", status=2)
    entry: dict[str, Any] = {"action": "delete_if_exists", "target": target}
    match = step.get("match")
    if isinstance(match, dict):
        entry["match"] = match.copy()
    not_found_ok = _cleanup_not_found_ok(step)
    if not_found_ok:
        entry["notFoundOk"] = True

    locator = _locator_for_target(locators, target)
    if not isinstance(backend, FixtureBridge):
        raise RunnerError("cleanup delete_if_exists requires fixture backend", status=2)
    delete_result = backend.delete_if_exists(locator, _mapping(match))
    _refresh_fixture_observation(observed, backend)
    if delete_result == "deleted":
        entries.append(entry)
        assertion = _cleanup_assertion_from_step(step, locators)
        if assertion is None:
            raise RunnerError("cleanup delete_if_exists requires verified post-cleanup assertion", status=2)
        _verify_postcondition(backend, observed, assertion, entries)
        return

    if delete_result == "mismatched":
        entries.append(entry)
        assertion = _cleanup_assertion_from_step(step, locators)
        if assertion is not None:
            _verify_postcondition(backend, observed, assertion, entries)
        raise RunnerError("Cleanup match predicate not satisfied", status=1)

    if not not_found_ok:
        raise JsonRpcError(
            ERROR_TARGET_NOT_FOUND,
            f"Target not found: {target}",
            {"locator": locator.copy()},
        )
    entry["notFound"] = True
    entries.append(entry)
    assertion = _cleanup_assertion_from_step(step, locators)
    if assertion is not None:
        _verify_postcondition(backend, observed, assertion, entries)


def _postcondition_from_step(
    step: dict[str, Any],
    locators: dict[str, Any],
) -> dict[str, Any] | None:
    postcondition = step.get("postcondition")
    if postcondition is None:
        return None
    if not isinstance(postcondition, dict):
        raise RunnerError("Malformed postcondition", status=2)
    target = postcondition.get("target")
    property_name = postcondition.get("property")
    if not isinstance(target, str) or not isinstance(property_name, str) or "equals" not in postcondition:
        raise RunnerError("Malformed postcondition", status=2)
    return {
        "target": _locator_for_target(locators, target),
        "targetName": target,
        "property": property_name,
        "equals": postcondition.get("equals"),
        **({"timeoutMs": postcondition["timeoutMs"]} if "timeoutMs" in postcondition else {}),
    }


def _wait_condition_from_step(step: dict[str, Any], locators: dict[str, Any]) -> dict[str, Any]:
    if "property" in step or "equals" in step:
        return _condition_from_mapping(step, locators)
    postcondition = step.get("postcondition")
    if isinstance(postcondition, dict):
        return _condition_from_mapping(postcondition, locators)
    raise RunnerError("Wait step requires property/equals or postcondition", status=2)


def _verify_postcondition(
    backend: Any,
    observed: dict[str, Any],
    condition: dict[str, Any],
    entries: list[dict[str, Any]],
) -> None:
    target = condition["target"]
    property_name = str(condition["property"])
    _validate_supported_property(property_name)
    wait_condition = {
        "target": condition.get("targetName", target),
        "property": property_name,
        "equals": condition.get("equals"),
    }
    if isinstance(backend, BridgeBackend):
        _wait_for_live_condition(
            backend,
            {
                "target": target,
                "property": property_name,
                "equals": condition.get("equals"),
                **({"timeoutMs": condition["timeoutMs"]} if "timeoutMs" in condition else {}),
            },
        )
        return
    else:
        actual = backend.property_for_assertion(target, property_name)
        if actual != condition.get("equals"):
            raise RunnerError("Postcondition not satisfied", status=1)
        entries.append({"action": "wait", "condition": wait_condition})


def _wait_for_live_condition(backend: BridgeBackend, condition: dict[str, Any]) -> None:
    """Validate and poll a live condition without issuing the blocking bridge wait RPC."""

    property_name = condition.get("property")
    if not isinstance(property_name, str):
        raise RunnerError("Malformed live wait condition", status=2)
    _validate_supported_property(property_name)
    backend.wait_for_property(condition)


def _live_condition_timeout_seconds(condition: dict[str, Any]) -> float:
    """Resolve a bounded condition-specific live wait budget."""

    timeout_ms = condition.get("timeoutMs")
    if timeout_ms is None:
        return _LIVE_PROPERTY_WAIT_TIMEOUT_SECONDS
    if isinstance(timeout_ms, bool) or not isinstance(timeout_ms, int) or not 1 <= timeout_ms <= _MAX_LIVE_PROPERTY_WAIT_TIMEOUT_MS:
        raise RunnerError("Live condition timeoutMs must be an integer from 1 to 30000", status=2)
    return timeout_ms / 1_000.0


def _append_action_entries(
    entries: list[dict[str, Any]],
    actions: list[dict[str, Any]],
    step: dict[str, Any],
) -> None:
    for action in actions:
        entry = deepcopy(action)
        if isinstance(step.get("reason"), str):
            entry["reason"] = step["reason"]
        if isinstance(step.get("postcondition"), dict):
            entry["postcondition"] = deepcopy(step["postcondition"])
        entries.append(entry)


def _cleanup_assertion_from_step(
    step: dict[str, Any],
    locators: dict[str, Any],
) -> dict[str, Any] | None:
    for key in ("postCleanupAssertion", "postcondition", "assertion"):
        assertion = step.get(key)
        if isinstance(assertion, dict):
            return _condition_from_mapping(assertion, locators)
    return None


def _execute_final_assertions(
    backend: FixtureBridge,
    observed: dict[str, Any],
    locators: dict[str, Any],
    scenario: dict[str, Any],
    entries: list[dict[str, Any]],
) -> None:
    for assertion in _final_assertion_mappings(scenario):
        _verify_postcondition(backend, observed, _condition_from_mapping(assertion, locators), entries)


def _final_assertion_mappings(scenario: dict[str, Any]) -> list[dict[str, Any]]:
    assertions: list[dict[str, Any]] = []
    for value in _sequence(scenario.get("finalStateAssertions")):
        if isinstance(value, dict):
            assertions.append(value)
    for value in _sequence(scenario.get("assertions")):
        if isinstance(value, dict) and value.get("finalState") is True:
            assertions.append(value)
    return assertions


def _condition_from_mapping(raw: dict[str, Any], locators: dict[str, Any]) -> dict[str, Any]:
    target = raw.get("target")
    property_name = raw.get("property")
    if not isinstance(target, str) or not isinstance(property_name, str) or "equals" not in raw:
        raise RunnerError("Malformed postcondition", status=2)
    _validate_supported_property(property_name)
    return {
        "target": _locator_for_target(locators, target),
        "property": property_name,
        "equals": raw.get("equals"),
        **({"timeoutMs": raw["timeoutMs"]} if "timeoutMs" in raw else {}),
    }


def _observe_entry(backend: FixtureBridge, observed: dict[str, Any]) -> dict[str, Any]:
    return {"action": "observe", "state": _sanitize({**backend.state(), **_observed_state(observed)})}


def _load_postcondition(
    automation_root: str | Path,
    locators: dict[str, Any],
    postcondition: str | Path | None,
) -> dict[str, Any] | None:
    if postcondition is None:
        return None

    raw = _load_json_under_root(automation_root, postcondition)
    return _condition_from_mapping(raw, locators)


def _load_fixture_backend(
    automation_root: str | Path, fixture: str | Path, generated_test_data: dict[str, str] | None = None
) -> FixtureBridge:
    fixture_document = _load_fixture_document(automation_root, fixture)
    return FixtureBridge(_normalize_fixture(expand_test_data_templates(fixture_document, generated_test_data or {})))


def _reject_live_cleanup_without_bridge_action(scenario: dict[str, Any]) -> None:
    for step in _sequence(scenario.get("cleanup")):
        if isinstance(step, dict) and step.get("action") == "delete_if_exists":
            raise RunnerError(
                "Live run does not support cleanup delete_if_exists until the bridge exposes a real cleanup action",
                status=2,
            )


def _fixture_observation(backend: FixtureBridge) -> dict[str, Any]:
    observed: dict[str, Any] = {}
    _refresh_fixture_observation(observed, backend)
    return observed


def _refresh_fixture_observation(observed: dict[str, Any], backend: FixtureBridge) -> None:
    state = backend.state()
    tree = backend.tree()
    current_page = state.get("currentPage") or state.get("page") or tree.get("page")
    observed.clear()
    observed.update(
        {
            "currentPage": current_page if isinstance(current_page, str) else "",
            "targets": [
                deepcopy(target)
                for target in _sequence(tree.get("elements"))
                if isinstance(target, dict)
            ],
        }
    )


def _create_backend(
    *,
    automation_root: str | Path,
    fixture: str | Path | None,
    bridge_url: str | None,
    token_env: str | None,
    bridge_session_id: str | None,
    window_binding: str | None,
    generated_test_data: dict[str, str] | None = None,
) -> tuple[Any, str]:
    has_fixture = fixture is not None
    has_bridge = bridge_url is not None
    if has_fixture and has_bridge:
        raise RunnerError("--fixture and --bridge-url are mutually exclusive", status=2)
    if not has_fixture and not has_bridge:
        raise RunnerError("Specify exactly one of --fixture or --bridge-url", status=2)
    if has_fixture:
        return _load_fixture_backend(automation_root, fixture, generated_test_data), "fixture"

    import rvr_v3.bridge_client as bridge_client

    client = BridgeClient(
        str(bridge_url),
        token_env=str(token_env or ""),
        bridge_session_id=str(bridge_session_id or ""),
        window_binding=str(window_binding or ""),
        transport_factory=bridge_client._TEST_TRANSPORT_FACTORY,
    )
    return BridgeBackend(client), "live"


def _load_fixture_document(automation_root: str | Path, fixture: str | Path) -> dict[str, Any]:
    return _load_json_under_root(automation_root, fixture)


def _observed_property(
    backend: FixtureBridge,
    observed: dict[str, Any],
    locator: dict[str, Any],
    property_name: str,
) -> Any:
    _validate_supported_property(property_name)
    target = _observed_target(observed, locator)
    if target is None and property_name == "visible":
        scoped_target = _observed_target(
            observed,
            locator,
            require_current_page=False,
            require_visible=False,
        )
        if _is_off_current_page(observed, scoped_target):
            return False
        if scoped_target is not None:
            return scoped_target.get("visible", True)
    if target is not None and property_name in target:
        return deepcopy(target[property_name])
    return backend.property(locator, property_name)


def _observed_target(
    observed: dict[str, Any],
    locator: dict[str, Any],
    *,
    require_current_page: bool = True,
    require_visible: bool = True,
) -> dict[str, Any] | None:
    matches = [
        target
        for target in _sequence(observed.get("targets"))
        if isinstance(target, dict)
        and (not require_visible or target.get("visible", True) is True)
        and (not require_current_page or _target_in_current_page(observed, target))
        and _target_matches_locator(target, locator)
    ]
    if len(matches) == 1:
        return matches[0]
    return None


def _target_in_current_page(observed: dict[str, Any], target: dict[str, Any]) -> bool:
    current_page = observed.get("currentPage")
    target_page = target.get("page")
    if not isinstance(current_page, str) or not current_page:
        return True
    if not isinstance(target_page, str) or not target_page:
        return True
    return target_page == current_page


def _is_off_current_page(observed: dict[str, Any], target: dict[str, Any] | None) -> bool:
    if target is None:
        return False
    return not _target_in_current_page(observed, target)


def _target_matches_locator(target: dict[str, Any], locator: dict[str, Any]) -> bool:
    for key, value in locator.items():
        if target.get(key) != value:
            return False
    return True


def _observed_state(observed: dict[str, Any]) -> dict[str, Any]:
    state: dict[str, Any] = {"currentPage": observed.get("currentPage", "")}
    for target in _sequence(observed.get("targets")):
        if isinstance(target, dict) and isinstance(target.get("testId"), str):
            state[str(target["testId"])] = {
                key: _observed_state_value(target, key, value)
                for key, value in target.items()
                if key in _OBSERVED_STATE_PROPERTY_KEYS
            }
    return {"targets": state} if state else {}


def _observed_state_value(target: dict[str, Any], key: str, value: Any) -> Any:
    if key in _OBSERVED_SECRET_VALUE_FIELDS:
        return REDACTED_SECRET_MARKER
    return deepcopy(value)


def _is_sensitive_observed_target(target: dict[str, Any]) -> bool:
    if target.get("sensitive") is True or "secretRef" in target or "secret_ref" in target:
        return True
    role = target.get("role")
    if isinstance(role, str) and role in SENSITIVE_ROLES:
        return True
    return any(
        _is_sensitive_target_context_value(target.get(field))
        for field in _SENSITIVE_TARGET_CONTEXT_FIELDS
    )


def _is_sensitive_target_context_value(value: Any) -> bool:
    if not isinstance(value, str):
        return False
    normalized = _normalize_field_name(value)
    return any(part in normalized for part in _SENSITIVE_TARGET_CONTEXT_PARTS)


def _proof_state(backend: FixtureBridge, observed: dict[str, Any]) -> dict[str, Any]:
    return {**backend.state(), **_observed_state(observed)}


def _target_name(locator: dict[str, Any]) -> str:
    for key in ("testId", "name", "role"):
        value = locator.get(key)
        if isinstance(value, str) and value:
            return value
    return json.dumps(locator, sort_keys=True, separators=(",", ":"))


def _run_async(awaitable: Any) -> Any:
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(awaitable)
    raise RunnerError("Live bridge runner cannot be called from an active event loop", status=2)


def _validate_supported_property(property_name: str) -> None:
    if property_name not in SAFE_PROPERTIES:
        raise JsonRpcError(
            ERROR_INVALID_REQUEST,
            f"property {property_name} is not allowlisted",
            {"property": property_name},
        )


def _cleanup_not_found_ok(step: dict[str, Any]) -> bool:
    return any(step.get(key) is True for key in _CLEANUP_SUCCESS_ALIAS_KEYS)


def _review_state(metadata: dict[str, Any]) -> str:
    review = metadata.get("review")
    if not isinstance(review, dict):
        return "generated"
    state = review.get("state", "generated")
    return str(state)


def _scenario_id(raw: dict[str, Any]) -> str:
    metadata = raw.get("metadata")
    if isinstance(metadata, dict) and isinstance(metadata.get("id"), str) and metadata["id"]:
        return metadata["id"]
    return "scenario"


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


def _locator_for_target(locators: dict[str, Any], target: str) -> dict[str, Any]:
    locator_map = locators.get("locators")
    if not isinstance(locator_map, dict):
        raise RunnerError("Expected locators mapping", status=2)
    locator_entry = locator_map.get(target)
    if not isinstance(locator_entry, dict):
        raise RunnerError(f"Target {target} is not defined in locators", status=2)
    bridge = locator_entry.get("bridge")
    if not isinstance(bridge, dict) or not bridge:
        raise RunnerError(f"Target {target} does not define bridge locator", status=2)
    return {str(key): value for key, value in bridge.items() if str(key) not in _BRIDGE_POLICY_KEYS}


def _create_bundle(automation_root: str | Path, output_dir: str | Path) -> EvidenceBundle:
    root = _resolve_path_under_root(automation_root, output_dir, must_exist=False)
    return EvidenceBundle.create(root, run_id=f"run-{uuid.uuid4().hex}")


def _load_json_under_root(automation_root: str | Path, path: str | Path) -> dict[str, Any]:
    target = _resolve_path_under_root(automation_root, path, must_exist=True)
    try:
        loaded = json.loads(
            target.read_text(encoding="utf-8-sig"),
            object_pairs_hook=_reject_duplicate_json_keys,
        )
    except json.JSONDecodeError as error:
        raise LoadError(f"Could not parse file: {Path(path).as_posix()}") from error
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


def _sequence(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _mapping(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _sanitize_error_data(value: Any) -> Any:
    return _sanitize(value, redact_common_fields=True)


def _sanitize(
    value: Any,
    *,
    field_name: str = "",
    redact_common_fields: bool = False,
) -> Any:
    del field_name
    return sanitize_artifact(value, redact_common_fields=redact_common_fields)


def _is_sensitive_field(field_name: str) -> bool:
    normalized = _normalize_field_name(field_name)
    return any(part in normalized for part in _SENSITIVE_KEY_PARTS)


def _normalize_field_name(field_name: str) -> str:
    return field_name.replace("-", "_").lower()


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()
