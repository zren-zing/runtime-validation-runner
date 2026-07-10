from __future__ import annotations

import hashlib
import importlib
import json
import sys
import time
from dataclasses import dataclass
from typing import Callable, Mapping, Protocol, Sequence

from scripts.client_automation_contracts import API_VERSION, CompiledStep
from scripts.client_automation_feedback import feedback_event


EXTERNAL_INPUT_FALLBACK_ACTIONS = frozenset({"click", "fill", "invoke", "drag", "type", "right_click", "double_click"})
POINTER_FALLBACK_ACTIONS = frozenset({"click", "fill", "type", "drag", "right_click", "double_click"})


@dataclass(frozen=True, slots=True)
class LiveRunConfig:
    window_binding_id: str | None = None
    allow_physical_input: bool = False
    require_physical_input_approval: bool = True
    post_action_wait_timeout_s: float = 2.0
    post_action_wait_interval_s: float = 0.1


class LiveStepDriver(Protocol):
    def perform(self, step: CompiledStep) -> Mapping[str, object]:
        ...


class PointerFallbackDriver(Protocol):
    def perform(self, step: CompiledStep) -> Mapping[str, object]:
        ...


class UiaLiveDriver:
    _SUPPORTED_SELECTORS = frozenset({"automationId", "name", "controlType"})
    _NOOP_ACTIONS = frozenset({"wait", "wait_visible", "assert", "read", "screenshot"})

    def __init__(
        self,
        root: object | None = None,
        root_provider: Callable[[], object] | None = None,
        window_message_sender: Callable[[object, str], object] | None = None,
    ) -> None:
        self._root = root
        self._root_provider = root_provider
        self._window_message_sender = window_message_sender or _send_window_message_action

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
            if step.action in EXTERNAL_INPUT_FALLBACK_ACTIONS:
                return _driver_failure(str(exc), "physical-input-required")
            return _driver_failure(str(exc), "uia-action-unsupported")

        return {"status": "passed"}

    def wait_for_step_target(
        self,
        step: CompiledStep,
        *,
        timeout_s: float = 2.0,
        interval_s: float = 0.1,
    ) -> Mapping[str, object]:
        deadline = time.monotonic() + max(0.0, timeout_s)
        last_result: Mapping[str, object] = _driver_failure("target not found", "locator-missing")
        while True:
            last_result = self._probe_target(step)
            if str(last_result.get("status", "")) == "passed":
                return last_result
            if time.monotonic() >= deadline:
                return last_result
            time.sleep(max(0.01, interval_s))

    def is_step_target_available(self, step: CompiledStep) -> Mapping[str, object]:
        return self._probe_target(step)

    def _probe_target(self, step: CompiledStep) -> Mapping[str, object]:
        locator = step.locator
        uia_locator = getattr(locator, "uia", None) if locator is not None else None
        if uia_locator is None:
            return _driver_failure("step has no UIA locator", "locator-missing")
        target = self._find_target(self._get_root(), getattr(uia_locator, "selectors", {}))
        if target is None:
            return _driver_failure("target not found", "locator-missing")
        return {"status": "passed"}

    def _get_root(self) -> object:
        if self._root_provider is not None:
            return self._root_provider()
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
            if _try_invoke(target):
                return
            _send_target_window_message(self._window_message_sender, target, "click")
        elif step.action == "right_click":
            _send_target_window_message(self._window_message_sender, target, "right_click")
        elif step.action == "double_click":
            _send_target_window_message(self._window_message_sender, target, "double_click")
        elif step.action == "drag":
            raise ValueError("UIA/window-message drag is unavailable")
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
    pointer_driver: PointerFallbackDriver | None = None,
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
    fallbacks: list[dict[str, object]] = []
    failure_status: str | None = None
    used_pointer_fallback = False
    physical_input: dict[str, object] = {"used": False}

    for index, step in enumerate(steps, start=1):
        next_step = steps[index] if index < len(steps) else None
        skip_result = _skip_current_step_when_next_target_ready(
            driver=driver,
            current_step=step,
            next_step=next_step,
        )
        if skip_result is not None:
            step_results.append(_step_result(step, "skipped", skip_result))
            continue

        driver_result = driver.perform(step)
        if (
            step.action in EXTERNAL_INPUT_FALLBACK_ACTIONS
            and str(driver_result.get("feedbackStatus", "")) == "physical-input-required"
        ):
            pointer_fallback_result = _try_pointer_fallback(
                step=step,
                uia_result=driver_result,
                pointer_driver=pointer_driver,
                config=live_config,
            )
            if pointer_fallback_result is not None:
                if pointer_fallback_result["passed"]:
                    used_pointer_fallback = True
                    coverage_gaps.append(_uia_action_required_gap(scenario_id, step))
                    fallbacks.append(_pointer_fallback_entry(step))
                    fallback_driver_result = {
                        "status": "passed-with-pointer-fallback",
                        "uiaResult": dict(driver_result),
                        "pointerResult": pointer_fallback_result["pointerResult"],
                    }
                    wait_result = _wait_for_next_step_after_success(
                        driver=driver,
                        current_step=step,
                        next_step=next_step,
                        config=live_config,
                    )
                    if wait_result is not None:
                        fallback_driver_result["postActionWait"] = wait_result
                    step_results.append(
                        _step_result(
                            step,
                            "passed-with-pointer-fallback",
                            fallback_driver_result,
                        )
                    )
                    continue

                failure_status = "failed-pointer-fallback"
                failure_result = {
                    "status": "failed-pointer-fallback",
                    "reason": pointer_fallback_result["reason"],
                    "feedbackStatus": "pointer-fallback-missing",
                    "requestedMapperAction": "capture-state",
                    "uiaResult": dict(driver_result),
                    "pointerResult": pointer_fallback_result["pointerResult"],
                }
                coverage_gaps.append(_coverage_gap(scenario_id, step, failure_result))
                feedback_events.append(
                    _feedback_event(
                        event_index=index,
                        scenario_id=scenario_id,
                        run_id=run_id,
                        step=step,
                        driver_result=failure_result,
                    )
                )
                step_results.append(_step_result(step, "failed-pointer-fallback", failure_result))
                break

            physical_input = _physical_input_metadata(step, live_config)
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

        wait_result = _wait_for_next_step_after_success(
            driver=driver,
            current_step=step,
            next_step=next_step,
            config=live_config,
        )
        if wait_result is not None:
            step_result["driverResult"]["postActionWait"] = wait_result
        step_results.append(step_result)

    if failure_status is None:
        status = "passed-with-pointer-fallback" if used_pointer_fallback else "passed"
        execution_status = "passed"
        automation_health = "known-fallback" if used_pointer_fallback else "healthy"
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
        "fallbacks": fallbacks,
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


def _try_pointer_fallback(
    *,
    step: CompiledStep,
    uia_result: Mapping[str, object],
    pointer_driver: PointerFallbackDriver | None,
    config: LiveRunConfig,
) -> dict[str, object] | None:
    if pointer_driver is None:
        return None
    if str(uia_result.get("feedbackStatus", "")) != "physical-input-required":
        return None
    if step.fallbackVia != "pointer" or step.action not in POINTER_FALLBACK_ACTIONS:
        return None

    try:
        pointer_result = dict(pointer_driver.perform(step))
    except Exception as exc:
        return {
            "passed": False,
            "reason": f"pointer fallback driver failed: {exc}",
            "pointerResult": {"status": "failed", "reason": str(exc)},
        }
    gate_failures = _pointer_gate_failures(pointer_result, config)
    if gate_failures:
        return {
            "passed": False,
            "reason": "pointer fallback failed reviewed gates: " + ", ".join(gate_failures),
            "pointerResult": pointer_result,
        }
    return {
        "passed": True,
        "reason": "uia-action-required",
        "pointerResult": pointer_result,
    }


def _pointer_gate_failures(
    pointer_result: Mapping[str, object],
    config: LiveRunConfig,
) -> list[str]:
    failures: list[str] = []

    if str(pointer_result.get("status", "")).lower() not in {"pass", "passed"}:
        failures.append("status")
    if pointer_result.get("uniqueMatch") is not True:
        failures.append("uniqueMatch")
    if not _is_minimum_confidence(pointer_result.get("confidence"), minimum=0.9):
        failures.append("confidence")
    if pointer_result.get("preActionRecapture") not in {"pass", True}:
        failures.append("preActionRecapture")
    if pointer_result.get("postcondition") not in {"pass", True}:
        failures.append("postcondition")
    if "windowBindingId" in pointer_result and pointer_result.get("windowBindingId") != config.window_binding_id:
        failures.append("windowBindingId")

    return failures


def _is_minimum_confidence(value: object, *, minimum: float) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    return float(value) >= minimum


def _pointer_fallback_entry(step: CompiledStep) -> dict[str, object]:
    return {
        "stepId": step.stepId,
        "from": step.via,
        "to": "pointer",
        "reason": "uia-action-required",
    }


def _uia_action_required_gap(
    scenario_id: str,
    step: CompiledStep,
) -> dict[str, object]:
    return {
        "scenarioId": scenario_id,
        "stepId": step.stepId,
        "action": step.action,
        "target": step.target,
        "driver": step.via,
        "fallbackDriver": step.fallbackVia,
        "reason": "uia-action-required",
    }


def _wait_for_next_step_after_success(
    *,
    driver: LiveStepDriver,
    current_step: CompiledStep,
    next_step: CompiledStep | None,
    config: LiveRunConfig,
) -> dict[str, object] | None:
    if next_step is None or current_step.action not in EXTERNAL_INPUT_FALLBACK_ACTIONS:
        return None
    wait_for_step_target = getattr(driver, "wait_for_step_target", None)
    if not callable(wait_for_step_target):
        return None
    result = wait_for_step_target(
        next_step,
        timeout_s=config.post_action_wait_timeout_s,
        interval_s=config.post_action_wait_interval_s,
    )
    return {
        "target": next_step.target,
        "status": str(result.get("status", "unknown")),
    }


def _skip_current_step_when_next_target_ready(
    *,
    driver: LiveStepDriver,
    current_step: CompiledStep,
    next_step: CompiledStep | None,
) -> dict[str, object] | None:
    if next_step is None or current_step.action not in EXTERNAL_INPUT_FALLBACK_ACTIONS:
        return None
    if not _is_idempotent_navigation_step(current_step):
        return None
    is_step_target_available = getattr(driver, "is_step_target_available", None)
    if not callable(is_step_target_available):
        return None
    current_result = is_step_target_available(current_step)
    if str(current_result.get("status", "")) != "passed":
        return None
    next_result = is_step_target_available(next_step)
    if str(next_result.get("status", "")) != "passed":
        return None
    return {
        "status": "skipped",
        "reason": "next target already available",
        "nextTarget": next_step.target,
    }


def _is_idempotent_navigation_step(step: CompiledStep) -> bool:
    if step.action != "click" or step.target is None:
        return False
    target = str(step.target)
    step_id = str(step.stepId)
    return (
        target.startswith("switch-panel-nav-")
        or target.endswith("-nav")
        or step_id.startswith("open-") and ("panel" in step_id or "tab" in step_id)
    )


def _physical_input_metadata(
    step: CompiledStep,
    config: LiveRunConfig,
) -> dict[str, object]:
    if step.action not in EXTERNAL_INPUT_FALLBACK_ACTIONS:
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


def _try_invoke(target: object) -> bool:
    get_pattern = getattr(target, "GetInvokePattern", None)
    if get_pattern is None:
        return False
    try:
        pattern = get_pattern()
    except Exception:
        return False
    invoke = getattr(pattern, "Invoke", None)
    if invoke is None:
        return False
    invoke()
    return True


def _send_target_window_message(
    sender: Callable[[object, str], object],
    target: object,
    action: str,
) -> None:
    try:
        result = sender(target, action)
    except Exception as exc:
        raise ValueError(f"UIA/window-message {action} is unavailable") from exc
    if result is False:
        raise ValueError(f"UIA/window-message {action} is unavailable")


def _send_window_message_action(
    target: object,
    action: str,
    post_message: Callable[[int, int, int, int], object] | None = None,
) -> bool:
    if sys.platform != "win32":
        raise RuntimeError("target-window messages require Windows")

    import ctypes

    if post_message is None:
        user32 = getattr(getattr(ctypes, "windll", None), "user32", None)
        if user32 is None:
            raise RuntimeError("user32 is required for target-window messages")
        user32.PostMessageW.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_void_p, ctypes.c_void_p]
        user32.PostMessageW.restype = ctypes.c_int

        def post_message(hwnd: int, message: int, wparam: int, lparam: int) -> object:
            return user32.PostMessageW(hwnd, message, wparam, lparam)

    window, hwnd = _control_or_ancestor_window(target)
    window_left, window_top, _, _ = _control_bounds(window)
    left, top, right, bottom = _control_bounds(target)
    x = max(0, int(((left + right) / 2) - window_left))
    y = max(0, int(((top + bottom) / 2) - window_top))
    lparam = (y << 16) | (x & 0xFFFF)

    WM_LBUTTONDOWN = 0x0201
    WM_LBUTTONUP = 0x0202
    WM_LBUTTONDBLCLK = 0x0203
    WM_RBUTTONDOWN = 0x0204
    WM_RBUTTONUP = 0x0205
    MK_LBUTTON = 0x0001
    MK_RBUTTON = 0x0002

    if action == "click":
        messages = ((WM_LBUTTONDOWN, MK_LBUTTON), (WM_LBUTTONUP, 0))
    elif action == "right_click":
        messages = ((WM_RBUTTONDOWN, MK_RBUTTON), (WM_RBUTTONUP, 0))
    elif action == "double_click":
        messages = ((WM_LBUTTONDOWN, MK_LBUTTON), (WM_LBUTTONUP, 0), (WM_LBUTTONDBLCLK, MK_LBUTTON), (WM_LBUTTONUP, 0))
    else:
        raise RuntimeError(f"unsupported target-window message action: {action}")

    for message, wparam in messages:
        if not post_message(hwnd, message, wparam, lparam):
            raise RuntimeError(f"PostMessageW failed for hwnd={hwnd}, action={action}")
    return True


def _control_or_ancestor_window(control: object) -> tuple[object, int]:
    current: object | None = control
    visited = 0
    while current is not None and visited < 64:
        handle = _optional_native_window_handle(current)
        if handle is not None:
            return current, handle
        get_parent = getattr(current, "GetParentControl", None)
        if not callable(get_parent):
            break
        current = get_parent()
        visited += 1
    raise RuntimeError("target control and ancestors do not expose NativeWindowHandle")


def _native_window_handle(control: object) -> int:
    handle = _optional_native_window_handle(control)
    if handle is None:
        raise RuntimeError("target control does not expose NativeWindowHandle")
    return handle


def _optional_native_window_handle(control: object) -> int | None:
    value = getattr(control, "NativeWindowHandle", None)
    try:
        handle = int(value)
    except (TypeError, ValueError):
        handle = 0
    if handle <= 0:
        return None
    return handle


def _control_bounds(control: object) -> tuple[int, int, int, int]:
    rectangle = getattr(control, "BoundingRectangle", None)
    if rectangle is None:
        raise RuntimeError("target control does not expose BoundingRectangle")
    if isinstance(rectangle, (tuple, list)) and len(rectangle) >= 4:
        return tuple(int(value) for value in rectangle[:4])  # type: ignore[return-value]
    values = []
    for attribute_name in ("left", "top", "right", "bottom"):
        if hasattr(rectangle, attribute_name):
            values.append(int(getattr(rectangle, attribute_name)))
    if len(values) == 4:
        return tuple(values)  # type: ignore[return-value]
    raise RuntimeError("target control exposes unsupported BoundingRectangle")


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
        "status": status
        if status in {"passed", "skipped", "passed-with-pointer-fallback", "failed-pointer-fallback"}
        else "failed-coverage",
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
