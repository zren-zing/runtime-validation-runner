from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Mapping

import yaml

from scripts.client_automation_contracts import API_VERSION, CompiledStep, ScenarioDefinitionV1
from scripts.client_automation_live import _run_id as live_run_id
from scripts.testing.common import emit, error, write_output


UIA_STATUSES = frozenset({"pass", "fail", "coverage-gap", "interactive-gap"})
VISION_STATUSES = frozenset({"pass", "fail"})
POINTER_STATUSES = frozenset({"pass", "fail"})
INTERACTIVE_ACTIONS = frozenset({"click", "fill", "invoke", "drag", "type", "read"})
VISUAL_PROOF_ACTIONS = frozenset({"wait", "assert", "screenshot", "wait_visible"})
POINTER_FALLBACK_ACTIONS = frozenset({"click", "fill", "drag", "type", "right_click", "double_click"})
MIN_POINTER_CONFIDENCE = 0.9


def load_runtime_config(path_text: str | None) -> tuple[Mapping[str, object], dict[str, str] | None]:
    if path_text is None:
        return {}, None

    path = Path(path_text)
    if not path.is_file():
        return {}, error(str(path), "runtime config is missing")
    try:
        text = path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        return {}, error(str(path), "invalid runtime config encoding")
    except OSError as exc:
        return {}, error(str(path), f"failed to read runtime config: {exc}")
    try:
        loaded = yaml.safe_load(text)
    except yaml.YAMLError:
        return {}, error(str(path), "invalid runtime config YAML")
    if not isinstance(loaded, Mapping):
        return {}, error(str(path), "runtime config must be a YAML object")
    return loaded, None


def load_fixture(fixture_text: str | None) -> tuple[Mapping[str, object], dict[str, str] | None]:
    if fixture_text is None:
        return {}, None
    try:
        loaded = json.loads(fixture_text)
    except json.JSONDecodeError as exc:
        return {}, error("fixture", f"invalid fixture JSON: {exc.msg}")
    if not isinstance(loaded, Mapping):
        return {}, error("fixture", "fixture must be a JSON object")
    steps = loaded.get("steps", {})
    if not isinstance(steps, Mapping):
        return {}, error("fixture.steps", "fixture steps must be a JSON object")
    for step_id, facts in steps.items():
        if not isinstance(facts, Mapping):
            return {}, error(f"fixture.steps.{step_id}", "step fixture must be a JSON object")
        uia_status = facts.get("uia", "pass")
        if uia_status not in UIA_STATUSES:
            return {}, error(f"fixture.steps.{step_id}.uia", f"unsupported UIA status '{uia_status}'")
        vision_status = facts.get("vision")
        if vision_status is not None and vision_status not in VISION_STATUSES:
            return {}, error(f"fixture.steps.{step_id}.vision", f"unsupported vision status '{vision_status}'")
        pointer = facts.get("pointer")
        if pointer is not None:
            if not isinstance(pointer, Mapping):
                return {}, error(f"fixture.steps.{step_id}.pointer", "pointer fixture must be a JSON object")
            pointer_status = pointer.get("status", "pass")
            if pointer_status not in POINTER_STATUSES:
                return {}, error(f"fixture.steps.{step_id}.pointer.status", f"unsupported pointer status '{pointer_status}'")
    return loaded, None


def execute_fixture_run(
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
    used_pointer_fallback = False

    for step in steps:
        assert isinstance(step, CompiledStep)
        facts = step_facts.get(step.stepId, {})
        uia_status = str(facts.get("uia", "pass"))
        vision_status = facts.get("vision")
        pointer_fact = facts.get("pointer")
        step_result = _base_step_result(step, uia_status, vision_status, pointer_fact)

        if uia_status == "pass":
            step_result["status"] = "passed"
        elif uia_status == "fail":
            step_result["status"] = "failed"
            failure_status = failure_status or "failed"
            automation_health = "failed"
        elif _can_use_pointer_fallback(step) and (
            uia_status == "interactive-gap" or uia_status == "coverage-gap"
        ):
            pointer_result = _pointer_fallback_result(pointer_fact)
            if pointer_result["status"] == "pass":
                step_result["status"] = "passed-with-pointer-fallback"
                used_pointer_fallback = True
                coverage_gaps.append(_coverage_gap(scenario.scenario_id, step, uia_status, "uia-action-required"))
                fallbacks.append(_pointer_fallback_entry(scenario.scenario_id, step, uia_status))
            else:
                step_result["status"] = "failed-pointer-fallback"
                step_result["pointerStatus"] = "fail"
                step_result["pointerFailureReason"] = pointer_result["reason"]
                coverage_gaps.append(_coverage_gap(scenario.scenario_id, step, uia_status, "pointer-fallback-missing"))
                failure_status = failure_status or "failed-pointer-fallback"
                if automation_health != "failed":
                    automation_health = "blocked"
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
    elif used_pointer_fallback:
        status = "passed-with-pointer-fallback"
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
        "runId": run_id(scenario.scenario_id, environment, source_hashes),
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


def compile_failure_result(
    *,
    environment: str,
    scenario: str,
    source_hashes: Mapping[str, str],
    errors: object,
    live: bool = False,
    window_binding_id: str | None = None,
) -> dict[str, object]:
    scenario_id = Path(scenario).stem if scenario else ""
    payload_run_id = live_run_id(scenario_id, environment, source_hashes) if live else run_id(scenario_id, environment, source_hashes)
    payload = {
        "apiVersion": API_VERSION,
        "command": "run",
        "runId": payload_run_id,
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


def run_id(scenario_id: str, environment: str, source_hashes: Mapping[str, str]) -> str:
    digest_input = {
        "environment": environment,
        "scenarioId": scenario_id,
        "sourceHashes": dict(source_hashes),
    }
    digest = hashlib.sha256(json.dumps(digest_input, sort_keys=True).encode("utf-8")).hexdigest()
    return f"run-{digest[:16]}"


def emit_or_write_run_result(args: object, payload: Mapping[str, object], exit_code: int) -> int:
    output_dir = getattr(args, "output_dir", None)
    if output_dir:
        output_error = write_output(Path(output_dir) / "result.json", payload)
        if output_error is not None:
            emit(config_error_payload("run", output_error))
            return 2
    else:
        emit(payload)
    return exit_code


def config_error_payload(
    command: str,
    item_error: Mapping[str, str],
    *,
    live: bool = False,
    window_binding_id: str | None = None,
) -> dict[str, object]:
    payload: dict[str, object] = {
        "status": "failed",
        "command": command,
        "config_error": dict(item_error),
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
    pointer_fact: object = None,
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
    if isinstance(pointer_fact, Mapping):
        result["pointerStatus"] = str(pointer_fact.get("status", "pass"))
    return result


def _can_use_visual_fallback(step: CompiledStep) -> bool:
    return step.fallbackVia == "vision" and step.action in VISUAL_PROOF_ACTIONS


def _can_use_pointer_fallback(step: CompiledStep) -> bool:
    return step.fallbackVia == "pointer" and step.action in POINTER_FALLBACK_ACTIONS


def _pointer_fallback_result(pointer_fact: object) -> dict[str, str]:
    if not isinstance(pointer_fact, Mapping):
        return {"status": "fail", "reason": "pointer-fact-missing"}
    if pointer_fact.get("status", "pass") != "pass":
        return {"status": "fail", "reason": "pointer-status-failed"}
    if pointer_fact.get("uniqueMatch") is not True:
        return {"status": "fail", "reason": "match-not-unique"}
    confidence = pointer_fact.get("confidence", 0.0)
    if not isinstance(confidence, (int, float)) or isinstance(confidence, bool) or float(confidence) < MIN_POINTER_CONFIDENCE:
        return {"status": "fail", "reason": "confidence-too-low"}
    if pointer_fact.get("preActionRecapture") != "pass":
        return {"status": "fail", "reason": "pre-action-recapture-failed"}
    if pointer_fact.get("postcondition") != "pass":
        return {"status": "fail", "reason": "postcondition-failed"}
    return {"status": "pass", "reason": ""}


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


def _pointer_fallback_entry(
    scenario_id: str,
    step: CompiledStep,
    uia_status: str,
) -> dict[str, object]:
    return {
        "scenarioId": scenario_id,
        "stepId": step.stepId,
        "action": step.action,
        "from": "uia",
        "to": "pointer",
        "uiaStatus": uia_status,
        "pointerStatus": "pass",
        "reason": "uia-action-required",
    }
