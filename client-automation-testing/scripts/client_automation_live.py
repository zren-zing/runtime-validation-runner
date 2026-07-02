from __future__ import annotations

import hashlib
import importlib
import json
from dataclasses import dataclass
from typing import Mapping, Protocol, Sequence

from scripts.client_automation_contracts import API_VERSION, CompiledStep
from scripts.client_automation_feedback import feedback_event


PHYSICAL_INPUT_ACTIONS = frozenset({"right_click", "double_click", "drag"})


@dataclass(frozen=True, slots=True)
class LiveRunConfig:
    window_binding_id: str | None = None
    allow_physical_input: bool = False
    require_physical_input_approval: bool = True


class LiveStepDriver(Protocol):
    def perform(self, step: CompiledStep) -> Mapping[str, object]:
        ...


class UiaLiveDriver:
    _SUPPORTED_SELECTORS = frozenset({"automationId", "name", "controlType"})
    _NOOP_ACTIONS = frozenset({"wait", "wait_visible", "assert", "read", "screenshot"})

    def __init__(self, root: object | None = None) -> None:
        self._root = root

    def perform(self, step: CompiledStep) -> Mapping[str, object]:
        locator = step.locator
        uia_locator = getattr(locator, "uia", None) if locator is not None else None
        if uia_locator is None:
            return _driver_failure("step has no UIA locator", "locator-missing")

        target = self._find_target(self._get_root(), getattr(uia_locator, "selectors", {}))
        if target is None:
            return _driver_failure("target not found", "locator-missing")

        try:
            self._perform_action(target, step)
        except Exception as exc:
            return _driver_failure(str(exc), "uia-action-unsupported")

        return {"status": "passed"}

    def _get_root(self) -> object:
        if self._root is None:
            self._root = _default_root()
        return self._root

    def _find_target(self, root: object, selectors: Mapping[str, object]) -> object | None:
        if _matches_selectors(root, selectors):
            return root

        for child in _children(root):
            match = self._find_target(child, selectors)
            if match is not None:
                return match

        return None

    def _perform_action(self, target: object, step: CompiledStep) -> None:
        if step.action == "click":
            _call_click(target, "Click")
        elif step.action in PHYSICAL_INPUT_ACTIONS:
            raise ValueError(f"physical input action is metadata-only: {step.action}")
        elif step.action == "fill":
            if "value" not in step.params:
                raise ValueError("fill action requires params.value")
            target.GetValuePattern().SetValue(str(step.params["value"]))
        elif step.action in self._NOOP_ACTIONS:
            return
        else:
            raise ValueError(f"unsupported UIA action '{step.action}'")


def execute_live_steps(
    *,
    scenario_id: str,
    steps: Sequence[CompiledStep],
    driver: LiveStepDriver,
    config: LiveRunConfig | None = None,
    source_hashes: Mapping[str, str] | None = None,
    environment: str = "live",
) -> dict[str, object]:
    live_config = config or LiveRunConfig()
    normalized_source_hashes = dict(source_hashes or {})
    run_id = _run_id(scenario_id, environment, normalized_source_hashes)
    step_results: list[dict[str, object]] = []
    coverage_gaps: list[dict[str, object]] = []
    feedback_events: list[dict[str, object]] = []
    failure_status: str | None = None
    physical_input: dict[str, object] = {"used": False}

    for index, step in enumerate(steps, start=1):
        if step.action in PHYSICAL_INPUT_ACTIONS:
            physical_input = _physical_input_metadata(step, live_config)
            driver_result = _physical_input_required_result(step)
        else:
            driver_result = driver.perform(step)
        step_status = str(driver_result.get("status", "passed"))
        step_result = _step_result(step, step_status, driver_result)

        if step_status != "passed":
            failure_status = failure_status or "failed-coverage"
            coverage_gaps.append(_coverage_gap(scenario_id, step, driver_result))
            feedback_events.append(
                _feedback_event(
                    event_index=index,
                    scenario_id=scenario_id,
                    run_id=run_id,
                    step=step,
                    driver_result=driver_result,
                )
            )
            step_results.append(step_result)
            break

        step_results.append(step_result)

    if failure_status is None:
        status = "passed"
        execution_status = "passed"
        automation_health = "healthy"
        ci_verdict = "pass"
    else:
        status = failure_status
        execution_status = "failed"
        automation_health = "blocked"
        ci_verdict = "fail"

    return {
        "apiVersion": API_VERSION,
        "command": "run",
        "mode": "live",
        "runId": run_id,
        "scenarioId": scenario_id,
        "status": status,
        "executionStatus": execution_status,
        "automationHealth": automation_health,
        "ciVerdict": ci_verdict,
        "environment": environment,
        "windowBindingId": live_config.window_binding_id,
        "steps": step_results,
        "fallbacks": [],
        "coverageGaps": coverage_gaps,
        "feedbackEvents": feedback_events,
        "artifacts": [],
        "physicalInput": physical_input,
        "diagnostics": {
            "sourceHashes": normalized_source_hashes,
            "allowPhysicalInput": live_config.allow_physical_input,
            "requirePhysicalInputApproval": live_config.require_physical_input_approval,
        },
        "redaction": {"enabled": True, "ruleset": API_VERSION},
    }


def _physical_input_metadata(
    step: CompiledStep,
    config: LiveRunConfig,
) -> dict[str, object]:
    if step.action not in PHYSICAL_INPUT_ACTIONS:
        return {"used": False}

    return {
        "used": False,
        "required": True,
        "reason": "uia-action-unsupported",
        "action": step.action,
        "target": step.target,
        "windowBindingId": config.window_binding_id,
        "idleState": "idle",
        "userApprovalRequired": bool(config.require_physical_input_approval),
        "userApprovalObtained": False,
    }


def _physical_input_required_result(step: CompiledStep) -> dict[str, object]:
    return {
        "status": "failed",
        "reason": f"physical input action requires explicit map repair or UIA exposure: {step.action}",
        "feedbackStatus": "physical-input-required",
        "requestedMapperAction": "capture-state",
    }


def _driver_failure(reason: str, feedback_status: str) -> dict[str, object]:
    return {
        "status": "failed",
        "reason": reason,
        "feedbackStatus": feedback_status,
        "requestedMapperAction": "capture-state",
    }


def _default_root() -> object:
    uiautomation = importlib.import_module("uiautomation")
    return uiautomation.GetRootControl()


def _matches_selectors(control: object, selectors: Mapping[str, object]) -> bool:
    if any(key not in UiaLiveDriver._SUPPORTED_SELECTORS for key in selectors):
        return False
    supported_selectors = {
        key: value
        for key, value in selectors.items()
        if key in UiaLiveDriver._SUPPORTED_SELECTORS
    }
    if not supported_selectors:
        return False

    return all(_control_property(control, key) == str(value) for key, value in supported_selectors.items())


def _control_property(control: object, selector_key: str) -> str | None:
    attribute_names = {
        "automationId": ("AutomationId", "AutomationIdProperty"),
        "name": ("Name",),
        "controlType": ("ControlTypeName", "ControlType"),
    }[selector_key]
    for attribute_name in attribute_names:
        if hasattr(control, attribute_name):
            value = getattr(control, attribute_name)
            if value is not None:
                return str(value)
    return None


def _children(control: object) -> tuple[object, ...]:
    get_children = getattr(control, "GetChildren", None)
    if get_children is None:
        return ()
    try:
        return tuple(get_children())
    except Exception:
        return ()


def _call_click(target: object, method_name: str, *, fallback: str | None = None) -> None:
    method = getattr(target, method_name, None)
    if method is None and fallback is not None:
        method = getattr(target, fallback, None)
    if method is None:
        raise ValueError(f"UIA control does not support {method_name}")
    method(simulateMove=False)


def _run_id(scenario_id: str, environment: str, source_hashes: Mapping[str, str]) -> str:
    digest_input = {
        "environment": environment,
        "scenarioId": scenario_id,
        "sourceHashes": dict(source_hashes),
        "mode": "live",
    }
    digest = hashlib.sha256(json.dumps(digest_input, sort_keys=True).encode("utf-8")).hexdigest()
    return f"run-{digest[:16]}"


def _step_result(
    step: CompiledStep,
    status: str,
    driver_result: Mapping[str, object],
) -> dict[str, object]:
    return {
        "stepId": step.stepId,
        "action": step.action,
        "target": step.target,
        "via": step.via,
        "fallbackVia": step.fallbackVia,
        "status": "passed" if status == "passed" else "failed-coverage",
        "driverResult": dict(driver_result),
    }


def _coverage_gap(
    scenario_id: str,
    step: CompiledStep,
    driver_result: Mapping[str, object],
) -> dict[str, object]:
    return {
        "scenarioId": scenario_id,
        "stepId": step.stepId,
        "action": step.action,
        "target": step.target,
        "driver": step.via,
        "fallbackDriver": step.fallbackVia,
        "reason": str(driver_result.get("feedbackStatus", "live-step-failed")),
    }


def _feedback_event(
    *,
    event_index: int,
    scenario_id: str,
    run_id: str,
    step: CompiledStep,
    driver_result: Mapping[str, object],
) -> dict[str, object]:
    return feedback_event(
        event_id=f"{run_id}-event-{event_index:03d}",
        scenario_id=scenario_id,
        step_id=step.stepId,
        action=step.action,
        target=step.target or "",
        status=str(driver_result.get("feedbackStatus", "live-step-failed")),
        reason=str(driver_result.get("reason", "live step failed")),
        requested_mapper_action=str(driver_result.get("requestedMapperAction", "inspect-live-step")),
    )
