from __future__ import annotations

import importlib.util
import json
import sys
from contextlib import contextmanager
from pathlib import Path
from types import ModuleType
from typing import Iterator, Mapping

import pytest


SKILL_ROOT = Path(__file__).resolve().parents[1]
FEEDBACK_SCRIPT = SKILL_ROOT / "scripts" / "client_automation_feedback.py"
LIVE_SCRIPT = SKILL_ROOT / "scripts" / "client_automation_live.py"


@contextmanager
def script_import_path() -> Iterator[None]:
    root = str(SKILL_ROOT)
    already_present = root in sys.path
    if not already_present:
        sys.path.insert(0, root)
    try:
        yield
    finally:
        if not already_present:
            sys.path.remove(root)


@contextmanager
def preserved_scripts_modules() -> Iterator[None]:
    original_modules = {
        name: module
        for name, module in sys.modules.items()
        if name == "scripts" or name.startswith("scripts.")
    }
    for name in original_modules:
        sys.modules.pop(name, None)
    try:
        yield
    finally:
        for name in [
            name
            for name in sys.modules
            if name == "scripts" or name.startswith("scripts.")
        ]:
            sys.modules.pop(name, None)
        sys.modules.update(original_modules)


def load_feedback_module() -> object:
    spec = importlib.util.spec_from_file_location(
        "client_automation_testing_feedback_live_test",
        FEEDBACK_SCRIPT,
    )
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    with script_import_path(), preserved_scripts_modules():
        spec.loader.exec_module(module)
    return module


def load_live_module() -> object:
    spec = importlib.util.spec_from_file_location(
        "client_automation_testing_live_test",
        LIVE_SCRIPT,
    )
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    with script_import_path(), preserved_scripts_modules():
        sys.modules[spec.name] = module
        try:
            spec.loader.exec_module(module)
        finally:
            sys.modules.pop(spec.name, None)
    return module


def test_load_live_module_does_not_leak_scripts_modules() -> None:
    scripts_modules = {
        name: module
        for name, module in sys.modules.items()
        if name == "scripts" or name.startswith("scripts.")
    }
    for name in scripts_modules:
        sys.modules.pop(name, None)

    try:
        load_live_module()

        leaked_scripts_modules = [
            name
            for name in sys.modules
            if name == "scripts" or name.startswith("scripts.")
        ]
        assert leaked_scripts_modules == []
    finally:
        for name in [
            name
            for name in sys.modules
            if name == "scripts" or name.startswith("scripts.")
        ]:
            sys.modules.pop(name, None)
        sys.modules.update(scripts_modules)


def test_load_live_module_restores_foreign_scripts_module() -> None:
    scripts_modules = {
        name: module
        for name, module in sys.modules.items()
        if name == "scripts" or name.startswith("scripts.")
    }
    foreign_scripts = ModuleType("scripts")

    for name in scripts_modules:
        sys.modules.pop(name, None)
    sys.modules["scripts"] = foreign_scripts

    try:
        load_live_module()

        restored_scripts_modules = {
            name: module
            for name, module in sys.modules.items()
            if name == "scripts" or name.startswith("scripts.")
        }
        assert restored_scripts_modules == {"scripts": foreign_scripts}
    finally:
        for name in [
            name
            for name in sys.modules
            if name == "scripts" or name.startswith("scripts.")
        ]:
            sys.modules.pop(name, None)
        sys.modules.update(scripts_modules)


feedback_module = load_feedback_module()
feedback_event = feedback_module.feedback_event
write_feedback = feedback_module.write_feedback
live_module = load_live_module()
CompiledStep = live_module.CompiledStep
execute_live_steps = live_module.execute_live_steps
LiveRunConfig = live_module.LiveRunConfig


class FakeLiveDriver:
    def __init__(self, missing_targets: set[str] | None = None) -> None:
        self.missing_targets = missing_targets or set()
        self.actions: list[tuple[str, str | None]] = []

    def perform(self, step: object) -> Mapping[str, object]:
        target = getattr(step, "target")
        self.actions.append((getattr(step, "action"), target))
        if target in self.missing_targets:
            return {
                "status": "failed",
                "reason": "target locator was not found",
                "feedbackStatus": "locator-missing",
                "requestedMapperAction": "repair-locator",
            }
        return {"status": "passed"}


class PhysicalInputRequiredDriver:
    def __init__(self) -> None:
        self.actions: list[tuple[str, str | None]] = []
        self.waited_for: list[str | None] = []

    def perform(self, step: object) -> Mapping[str, object]:
        self.actions.append((getattr(step, "action"), getattr(step, "target")))
        return {
            "status": "failed",
            "reason": "UIA/window-message action was unavailable",
            "feedbackStatus": "physical-input-required",
            "requestedMapperAction": "capture-state",
        }

    def wait_for_step_target(
        self,
        step: object,
        *,
        timeout_s: float = 2.0,
        interval_s: float = 0.1,
    ) -> Mapping[str, object]:
        self.waited_for.append(getattr(step, "target"))
        return {"status": "passed"}


class ReviewedPointerDriver:
    def __init__(self, result: Mapping[str, object]) -> None:
        self.result = result
        self.actions: list[tuple[str, str | None]] = []

    def perform(self, step: object) -> Mapping[str, object]:
        self.actions.append((getattr(step, "action"), getattr(step, "target")))
        return self.result


class RaisingPointerDriver:
    def perform(self, step: object) -> Mapping[str, object]:
        raise RuntimeError("pointer recapture failed")


class WaitingLiveDriver(FakeLiveDriver):
    def __init__(self) -> None:
        super().__init__(missing_targets={"delayed-button"})
        self.waited_for: list[str | None] = []

    def wait_for_step_target(
        self,
        step: object,
        *,
        timeout_s: float = 2.0,
        interval_s: float = 0.1,
    ) -> Mapping[str, object]:
        target = getattr(step, "target")
        self.waited_for.append(target)
        self.missing_targets.discard(str(target))
        return {"status": "passed"}


class AlreadyReadyLiveDriver(FakeLiveDriver):
    def __init__(self) -> None:
        super().__init__()
        self.probed: list[str | None] = []

    def is_step_target_available(self, step: object) -> Mapping[str, object]:
        self.probed.append(getattr(step, "target"))
        return {"status": "passed"}


class NextReadyOnlyLiveDriver(FakeLiveDriver):
    def __init__(self) -> None:
        super().__init__()
        self.probed: list[str | None] = []

    def is_step_target_available(self, step: object) -> Mapping[str, object]:
        target = getattr(step, "target")
        self.probed.append(target)
        return {"status": "passed"} if target == "ready-button" else {"status": "failed"}


class ExplicitFailureStatusDriver:
    def perform(self, step: object) -> Mapping[str, object]:
        return {
            "status": "failed",
            "failureStatus": "failed",
            "reason": "target locator was not found",
            "feedbackStatus": "locator-missing",
            "requestedMapperAction": "repair-locator",
        }


class FakeValuePattern:
    def __init__(self) -> None:
        self.values: list[str] = []

    def SetValue(self, value: str) -> None:
        self.values.append(value)


class FakeInvokePattern:
    def __init__(self) -> None:
        self.invocations = 0

    def Invoke(self) -> None:
        self.invocations += 1


class FakeControl:
    def __init__(
        self,
        *,
        automation_id: str | None = None,
        name: str | None = None,
        control_type: str | None = None,
        children: tuple["FakeControl", ...] = (),
        value_pattern: FakeValuePattern | None = None,
        invoke_pattern: FakeInvokePattern | None = None,
        native_window_handle: int = 1001,
        bounding_rectangle: object | None = None,
    ) -> None:
        self.AutomationId = automation_id
        self.Name = name
        self.ControlTypeName = control_type
        self.children = children
        self.clicks: list[bool] = []
        self.right_clicks: list[bool] = []
        self.double_clicks: list[bool] = []
        self.value_pattern = value_pattern
        self.invoke_pattern = invoke_pattern
        self.NativeWindowHandle = native_window_handle
        self.BoundingRectangle = bounding_rectangle or (10, 20, 110, 60)

    def GetChildren(self) -> tuple["FakeControl", ...]:
        return self.children

    def Click(self, *, simulateMove: bool) -> None:
        self.clicks.append(simulateMove)

    def RightClick(self, *, simulateMove: bool) -> None:
        self.right_clicks.append(simulateMove)

    def DoubleClick(self, *, simulateMove: bool) -> None:
        self.double_clicks.append(simulateMove)

    def GetValuePattern(self) -> FakeValuePattern:
        if self.value_pattern is None:
            raise RuntimeError("value pattern unavailable")
        return self.value_pattern

    def GetInvokePattern(self) -> FakeInvokePattern:
        if self.invoke_pattern is None:
            raise RuntimeError("invoke pattern unavailable")
        return self.invoke_pattern


class FakeClickOnlyControl(FakeControl):
    def RightClick(self, *, simulateMove: bool) -> None:
        raise AttributeError("right click unavailable")

    def DoubleClick(self, *, simulateMove: bool) -> None:
        raise AttributeError("double click unavailable")


class FakeLocatorLane:
    def __init__(self, selectors: Mapping[str, str]) -> None:
        self.selectors = selectors


class FakeLocator:
    def __init__(self, uia: FakeLocatorLane | None) -> None:
        self.uia = uia


def _compiled_step(
    *,
    step_id: str,
    action: str = "click",
    target: str | None = "device-node",
    via: str | None = "uia",
    fallback_via: str | None = None,
) -> object:
    return CompiledStep(
        stepId=step_id,
        action=action,
        target=target,
        via=via,
        fallbackVia=fallback_via,
        params={},
    )


def _uia_step(
    *,
    selectors: Mapping[str, str] | None,
    action: str = "click",
    params: Mapping[str, object] | None = None,
) -> object:
    lane = FakeLocatorLane(selectors) if selectors is not None else None
    return CompiledStep(
        stepId="press",
        action=action,
        target="submit-button",
        via="uia",
        fallbackVia=None,
        params=params or {},
        locator=FakeLocator(uia=lane),
    )


def test_execute_live_steps_passes_with_fake_driver() -> None:
    driver = FakeLiveDriver()

    payload = execute_live_steps(
        scenario_id="open-device-menu",
        environment="live",
        steps=(_compiled_step(step_id="open-menu", action="click", target="submit-button"),),
        driver=driver,
        source_hashes={"scenario.yaml": "sha256:abc"},
        config=LiveRunConfig(window_binding_id="binding-001"),
    )

    assert payload["command"] == "run"
    assert payload["mode"] == "live"
    assert payload["windowBindingId"] == "binding-001"
    assert payload["physicalInput"] == {"used": False}
    assert payload["status"] == "passed"
    assert payload["executionStatus"] == "passed"
    assert payload["automationHealth"] == "healthy"
    assert payload["diagnostics"]["sourceHashes"] == {"scenario.yaml": "sha256:abc"}
    assert payload["feedbackEvents"] == []
    assert driver.actions == [("click", "submit-button")]


def test_execute_live_steps_waits_for_next_target_after_mutating_step() -> None:
    driver = WaitingLiveDriver()

    payload = execute_live_steps(
        scenario_id="open-delayed-panel",
        environment="live",
        steps=(
            _compiled_step(step_id="open-panel", action="click", target="panel-tab"),
            _compiled_step(step_id="press-delayed", action="click", target="delayed-button"),
        ),
        driver=driver,
        config=LiveRunConfig(window_binding_id="binding-001"),
    )

    assert payload["status"] == "passed"
    assert payload["steps"][0]["driverResult"]["postActionWait"] == {
        "target": "delayed-button",
        "status": "passed",
    }
    assert driver.waited_for == ["delayed-button"]
    assert driver.actions == [("click", "panel-tab"), ("click", "delayed-button")]


def test_execute_live_steps_skips_current_action_when_next_target_is_already_available() -> None:
    driver = AlreadyReadyLiveDriver()

    payload = execute_live_steps(
        scenario_id="open-ready-panel",
        environment="live",
        steps=(
            _compiled_step(step_id="open-panel", action="click", target="switch-panel-nav-ready"),
            _compiled_step(step_id="press-ready", action="click", target="ready-button"),
        ),
        driver=driver,
        config=LiveRunConfig(window_binding_id="binding-001"),
    )

    assert payload["status"] == "passed"
    assert payload["steps"][0]["status"] == "skipped"
    assert payload["steps"][0]["driverResult"] == {
        "status": "skipped",
        "reason": "next target already available",
        "nextTarget": "ready-button",
    }
    assert driver.probed == ["switch-panel-nav-ready", "ready-button"]
    assert driver.actions == [("click", "ready-button")]


def test_execute_live_steps_does_not_skip_business_action_when_next_target_is_available() -> None:
    driver = AlreadyReadyLiveDriver()

    payload = execute_live_steps(
        scenario_id="submit-dialog",
        environment="live",
        steps=(
            _compiled_step(step_id="submit-dialog", action="click", target="favorite-tree-group-dialog-confirm"),
            _compiled_step(step_id="assert-list", action="assert", target="favorite-tree-list"),
        ),
        driver=driver,
        config=LiveRunConfig(window_binding_id="binding-001"),
    )

    assert payload["status"] == "passed"
    assert payload["steps"][0]["status"] == "passed"
    assert driver.actions == [
        ("click", "favorite-tree-group-dialog-confirm"),
        ("assert", "favorite-tree-list"),
    ]


def test_execute_live_steps_does_not_skip_navigation_when_current_target_is_missing() -> None:
    driver = NextReadyOnlyLiveDriver()

    payload = execute_live_steps(
        scenario_id="open-stale-panel",
        environment="live",
        steps=(
            _compiled_step(step_id="open-panel", action="click", target="switch-panel-nav-ready"),
            _compiled_step(step_id="press-ready", action="click", target="ready-button"),
        ),
        driver=driver,
        config=LiveRunConfig(window_binding_id="binding-001"),
    )

    assert payload["status"] == "passed"
    assert payload["steps"][0]["status"] == "passed"
    assert driver.probed == ["switch-panel-nav-ready"]
    assert driver.actions == [("click", "switch-panel-nav-ready"), ("click", "ready-button")]


def test_execute_live_steps_routes_right_click_to_driver_before_physical_fallback() -> None:
    driver = FakeLiveDriver()

    payload = execute_live_steps(
        scenario_id="open-device-menu",
        environment="live",
        steps=(
            _compiled_step(
                step_id="open-menu",
                action="right_click",
                target="device-node",
            ),
        ),
        driver=driver,
        config=LiveRunConfig(
            window_binding_id="binding-001",
            allow_physical_input=True,
            require_physical_input_approval=False,
        ),
    )

    assert payload["physicalInput"] == {"used": False}
    assert payload["status"] == "passed"
    assert payload["feedbackEvents"] == []
    assert driver.actions == [("right_click", "device-node")]


def test_execute_live_steps_keeps_click_physical_input_unused() -> None:
    driver = FakeLiveDriver()

    payload = execute_live_steps(
        scenario_id="open-device-menu",
        environment="live",
        steps=(_compiled_step(step_id="open-menu", action="click", target="device-node"),),
        driver=driver,
        config=LiveRunConfig(
            window_binding_id="binding-001",
            allow_physical_input=True,
            require_physical_input_approval=False,
        ),
    )

    assert payload["physicalInput"] == {"used": False}
    assert driver.actions == [("click", "device-node")]


def test_execute_live_steps_records_physical_input_only_after_driver_requires_it() -> None:
    driver = PhysicalInputRequiredDriver()

    payload = execute_live_steps(
        scenario_id="open-device-menu",
        environment="live",
        steps=(_compiled_step(step_id="open-menu", action="double_click", target="device-node"),),
        driver=driver,
        config=LiveRunConfig(
            window_binding_id="binding-001",
            allow_physical_input=True,
            require_physical_input_approval=True,
        ),
    )

    assert payload["physicalInput"]["action"] == "double_click"
    assert payload["physicalInput"]["used"] is False
    assert payload["physicalInput"]["required"] is True
    assert payload["physicalInput"]["userApprovalRequired"] is True
    assert payload["physicalInput"]["userApprovalObtained"] is False
    assert payload["status"] == "failed-coverage"
    assert payload["feedbackEvents"][0]["status"] == "physical-input-required"


def test_execute_live_steps_uses_reviewed_pointer_fallback_when_uia_requires_physical_input() -> None:
    driver = PhysicalInputRequiredDriver()
    pointer_driver = ReviewedPointerDriver(
        {
            "status": "pass",
            "uniqueMatch": True,
            "confidence": 0.94,
            "preActionRecapture": "pass",
            "postcondition": "pass",
            "windowBindingId": "binding-001",
        }
    )

    payload = execute_live_steps(
        scenario_id="open-device-menu",
        environment="live",
        steps=(
            _compiled_step(
                step_id="open-menu",
                action="double_click",
                target="device-node",
                fallback_via="pointer",
            ),
        ),
        driver=driver,
        pointer_driver=pointer_driver,
        config=LiveRunConfig(window_binding_id="binding-001"),
    )

    assert payload["status"] == "passed-with-pointer-fallback"
    assert payload["executionStatus"] == "passed"
    assert payload["automationHealth"] == "known-fallback"
    assert payload["ciVerdict"] == "pass"
    assert payload["physicalInput"] == {"used": False}
    assert payload["steps"][0]["status"] == "passed-with-pointer-fallback"
    assert payload["steps"][0]["driverResult"]["pointerResult"]["confidence"] == 0.94
    assert payload["fallbacks"] == [
        {
            "stepId": "open-menu",
            "from": "uia",
            "to": "pointer",
            "reason": "uia-action-required",
        }
    ]
    assert payload["coverageGaps"] == [
        {
            "scenarioId": "open-device-menu",
            "stepId": "open-menu",
            "action": "double_click",
            "target": "device-node",
            "driver": "uia",
            "fallbackDriver": "pointer",
            "reason": "uia-action-required",
        }
    ]
    assert payload["feedbackEvents"] == []
    assert driver.actions == [("double_click", "device-node")]
    assert pointer_driver.actions == [("double_click", "device-node")]


def test_execute_live_steps_waits_for_next_target_after_pointer_fallback() -> None:
    driver = PhysicalInputRequiredDriver()
    pointer_driver = ReviewedPointerDriver(
        {
            "status": "pass",
            "uniqueMatch": True,
            "confidence": 0.94,
            "preActionRecapture": "pass",
            "postcondition": "pass",
        }
    )

    payload = execute_live_steps(
        scenario_id="open-device-menu",
        environment="live",
        steps=(
            _compiled_step(
                step_id="open-menu",
                action="double_click",
                target="device-node",
                fallback_via="pointer",
            ),
            _compiled_step(step_id="press-ready", action="click", target="ready-button"),
        ),
        driver=driver,
        pointer_driver=pointer_driver,
        config=LiveRunConfig(window_binding_id="binding-001"),
    )

    assert payload["steps"][0]["driverResult"]["postActionWait"] == {
        "target": "ready-button",
        "status": "passed",
    }
    assert driver.waited_for == ["ready-button"]


def test_execute_live_steps_fails_closed_when_pointer_fallback_is_not_uniquely_reviewed() -> None:
    driver = PhysicalInputRequiredDriver()
    pointer_driver = ReviewedPointerDriver(
        {
            "status": "pass",
            "uniqueMatch": False,
            "confidence": 0.97,
            "preActionRecapture": "pass",
            "postcondition": "pass",
            "windowBindingId": "binding-001",
        }
    )

    payload = execute_live_steps(
        scenario_id="open-device-menu",
        environment="live",
        steps=(
            _compiled_step(
                step_id="open-menu",
                action="double_click",
                target="device-node",
                fallback_via="pointer",
            ),
        ),
        driver=driver,
        pointer_driver=pointer_driver,
        config=LiveRunConfig(window_binding_id="binding-001"),
    )

    assert payload["status"] == "failed-pointer-fallback"
    assert payload["executionStatus"] == "failed"
    assert payload["automationHealth"] == "blocked"
    assert payload["ciVerdict"] == "fail"
    assert payload["physicalInput"] == {"used": False}
    assert payload["steps"][0]["status"] == "failed-pointer-fallback"
    assert payload["coverageGaps"][0]["reason"] == "pointer-fallback-missing"
    assert payload["feedbackEvents"][0]["status"] == "pointer-fallback-missing"
    assert "uniqueMatch" in payload["feedbackEvents"][0]["reason"]
    assert driver.actions == [("double_click", "device-node")]
    assert pointer_driver.actions == [("double_click", "device-node")]


def test_execute_live_steps_fails_closed_when_pointer_driver_errors() -> None:
    driver = PhysicalInputRequiredDriver()

    payload = execute_live_steps(
        scenario_id="open-device-menu",
        environment="live",
        steps=(
            _compiled_step(
                step_id="open-menu",
                action="double_click",
                target="device-node",
                fallback_via="pointer",
            ),
        ),
        driver=driver,
        pointer_driver=RaisingPointerDriver(),
        config=LiveRunConfig(window_binding_id="binding-001"),
    )

    assert payload["status"] == "failed-pointer-fallback"
    assert payload["steps"][0]["status"] == "failed-pointer-fallback"
    assert payload["coverageGaps"][0]["reason"] == "pointer-fallback-missing"
    assert payload["feedbackEvents"][0]["status"] == "pointer-fallback-missing"
    assert "pointer recapture failed" in payload["feedbackEvents"][0]["reason"]
    assert payload["physicalInput"] == {"used": False}


def test_uia_live_driver_matches_automation_id_and_clicks() -> None:
    invoke_pattern = FakeInvokePattern()
    target = FakeControl(automation_id="submit", invoke_pattern=invoke_pattern)
    root = FakeControl(children=(target,))
    driver = live_module.UiaLiveDriver(root=root)

    result = driver.perform(_uia_step(selectors={"automationId": "submit"}))

    assert result == {"status": "passed"}
    assert invoke_pattern.invocations == 1
    assert target.clicks == []


def test_uia_live_driver_recurses_into_child_controls() -> None:
    invoke_pattern = FakeInvokePattern()
    target = FakeControl(automation_id="nested-submit", name="Submit", invoke_pattern=invoke_pattern)
    root = FakeControl(children=(FakeControl(children=(target,)),))
    driver = live_module.UiaLiveDriver(root=root)

    result = driver.perform(_uia_step(selectors={"automationId": "nested-submit", "name": "Submit"}))

    assert result == {"status": "passed"}
    assert invoke_pattern.invocations == 1
    assert target.clicks == []


def test_uia_live_driver_missing_locator_returns_locator_missing() -> None:
    driver = live_module.UiaLiveDriver(root=FakeControl(automation_id="submit"))
    step = CompiledStep(
        stepId="press",
        action="click",
        target="submit-button",
        via="uia",
        fallbackVia=None,
        params={},
    )

    result = driver.perform(step)

    assert result == {
        "status": "failed",
        "reason": "step has no UIA locator",
        "feedbackStatus": "locator-missing",
        "requestedMapperAction": "capture-state",
    }


def test_uia_live_driver_empty_selectors_do_not_match_arbitrary_root() -> None:
    driver = live_module.UiaLiveDriver(root=FakeControl(automation_id="submit"))

    result = driver.perform(_uia_step(selectors={}))

    assert result == {
        "status": "failed",
        "reason": "target not found",
        "feedbackStatus": "locator-missing",
        "requestedMapperAction": "capture-state",
    }


def test_uia_live_driver_unknown_selector_key_does_not_match() -> None:
    driver = live_module.UiaLiveDriver(root=FakeControl(automation_id="submit"))

    result = driver.perform(_uia_step(selectors={"automationId": "submit", "unknown": "value"}))

    assert result == {
        "status": "failed",
        "reason": "target not found",
        "feedbackStatus": "locator-missing",
        "requestedMapperAction": "capture-state",
    }


def test_uia_live_driver_fill_uses_value_pattern() -> None:
    value_pattern = FakeValuePattern()
    target = FakeControl(automation_id="username", value_pattern=value_pattern)
    driver = live_module.UiaLiveDriver(root=FakeControl(children=(target,)))

    result = driver.perform(
        _uia_step(
            action="fill",
            selectors={"automationId": "username"},
            params={"value": 123},
        )
    )

    assert result == {"status": "passed"}
    assert value_pattern.values == ["123"]


def test_uia_live_driver_click_uses_window_message_layer_without_physical_mouse() -> None:
    sent_messages: list[tuple[str, int, tuple[int, int, int, int]]] = []
    target = FakeControl(automation_id="submit")
    driver = live_module.UiaLiveDriver(
        root=target,
        window_message_sender=lambda control, action: sent_messages.append(
            (action, control.NativeWindowHandle, control.BoundingRectangle)
        ),
    )

    result = driver.perform(_uia_step(action="click", selectors={"automationId": "submit"}))

    assert result == {"status": "passed"}
    assert sent_messages == [("click", 1001, (10, 20, 110, 60))]
    assert target.clicks == []


def test_window_message_sender_uses_ancestor_window_handle_for_handleless_qml_control() -> None:
    class Rect:
        def __init__(self, left: int, top: int, right: int, bottom: int) -> None:
            self.left = left
            self.top = top
            self.right = right
            self.bottom = bottom

    parent = FakeControl(
        automation_id="window",
        native_window_handle=2002,
        bounding_rectangle=Rect(100, 100, 500, 400),
    )
    target = FakeControl(
        automation_id="qml-button",
        native_window_handle=0,
        bounding_rectangle=Rect(130, 160, 190, 200),
    )
    target.GetParentControl = lambda: parent  # type: ignore[attr-defined]
    posted: list[tuple[int, int, int, int]] = []

    assert live_module._send_window_message_action(
        target,
        "click",
        post_message=lambda hwnd, message, wparam, lparam: posted.append((hwnd, message, wparam, lparam)) or True,
    )

    assert [item[0] for item in posted] == [2002, 2002]
    assert [item[3] for item in posted] == [((80 << 16) | 60), ((80 << 16) | 60)]
    assert target.clicks == []


def test_uia_live_driver_right_click_uses_window_message_layer_without_physical_mouse() -> None:
    sent_messages: list[tuple[str, int, tuple[int, int, int, int]]] = []
    target = FakeControl(automation_id="submit")
    driver = live_module.UiaLiveDriver(
        root=target,
        window_message_sender=lambda control, action: sent_messages.append(
            (action, control.NativeWindowHandle, control.BoundingRectangle)
        ),
    )

    result = driver.perform(_uia_step(action="right_click", selectors={"automationId": "submit"}))

    assert result == {"status": "passed"}
    assert sent_messages == [("right_click", 1001, (10, 20, 110, 60))]
    assert target.clicks == []
    assert target.right_clicks == []


def test_uia_live_driver_double_click_uses_window_message_layer_without_physical_mouse() -> None:
    sent_messages: list[tuple[str, int, tuple[int, int, int, int]]] = []
    target = FakeControl(automation_id="submit")
    driver = live_module.UiaLiveDriver(
        root=target,
        window_message_sender=lambda control, action: sent_messages.append(
            (action, control.NativeWindowHandle, control.BoundingRectangle)
        ),
    )

    result = driver.perform(_uia_step(action="double_click", selectors={"automationId": "submit"}))

    assert result == {"status": "passed"}
    assert sent_messages == [("double_click", 1001, (10, 20, 110, 60))]
    assert target.clicks == []
    assert target.double_clicks == []


def test_uia_live_driver_never_calls_uia_mouse_helpers_for_click_actions() -> None:
    class MouseHelperControl(FakeControl):
        def Click(self, *, simulateMove: bool) -> None:
            raise AssertionError("physical mouse helper must not be called")

        def RightClick(self, *, simulateMove: bool) -> None:
            raise AssertionError("physical mouse helper must not be called")

        def DoubleClick(self, *, simulateMove: bool) -> None:
            raise AssertionError("physical mouse helper must not be called")

    target = MouseHelperControl(automation_id="submit", native_window_handle=0)
    driver = live_module.UiaLiveDriver(root=target, window_message_sender=lambda control, action: False)

    result = driver.perform(_uia_step(action="right_click", selectors={"automationId": "submit"}))

    assert result == {
        "status": "failed",
        "reason": "UIA/window-message right_click is unavailable",
        "feedbackStatus": "physical-input-required",
        "requestedMapperAction": "capture-state",
    }


def test_uia_live_driver_refreshes_root_for_dynamic_state_between_steps() -> None:
    menu_item = FakeControl(automation_id="menu.favorite")
    sent_messages: list[str] = []
    roots = iter(
        [
            FakeControl(automation_id="device-node"),
            FakeControl(children=(menu_item,)),
        ]
    )
    driver = live_module.UiaLiveDriver(
        root_provider=lambda: next(roots),
        window_message_sender=lambda control, action: sent_messages.append(action),
    )

    first = driver.perform(_uia_step(action="right_click", selectors={"automationId": "device-node"}))
    second = driver.perform(_uia_step(action="click", selectors={"automationId": "menu.favorite"}))

    assert first == {"status": "passed"}
    assert second == {"status": "passed"}
    assert sent_messages == ["right_click", "click"]
    assert menu_item.clicks == []


def test_execute_live_steps_emits_feedback_for_missing_target() -> None:
    driver = FakeLiveDriver(missing_targets={"device-node"})

    payload = execute_live_steps(
        scenario_id="open-device-menu",
        environment="live",
        steps=(_compiled_step(step_id="open-menu"),),
        driver=driver,
        source_hashes={"scenario.yaml": "sha256:abc"},
        config=LiveRunConfig(window_binding_id="binding-001"),
    )

    assert payload["windowBindingId"] == "binding-001"
    assert payload["physicalInput"] == {"used": False}
    assert payload["status"] == "failed-coverage"
    assert payload["executionStatus"] == "failed"
    assert payload["automationHealth"] == "blocked"
    assert payload["steps"][0]["status"] == "failed-coverage"
    assert len(payload["steps"]) == 1
    assert driver.actions == [("click", "device-node")]
    assert payload["feedbackEvents"][0]["status"] == "locator-missing"
    assert payload["coverageGaps"][0]["stepId"] == "open-menu"


def test_execute_live_steps_ignores_driver_failure_status_for_coverage_failure() -> None:
    driver = ExplicitFailureStatusDriver()

    payload = execute_live_steps(
        scenario_id="open-device-menu",
        environment="live",
        steps=(_compiled_step(step_id="open-menu"),),
        driver=driver,
        source_hashes={"scenario.yaml": "sha256:abc"},
        config=LiveRunConfig(window_binding_id="binding-001"),
    )

    assert payload["status"] == "failed-coverage"
    assert payload["steps"][0]["status"] == "failed-coverage"
    assert payload["feedbackEvents"][0]["status"] == "locator-missing"
    assert payload["coverageGaps"] == [
        {
            "scenarioId": "open-device-menu",
            "stepId": "open-menu",
            "action": "click",
            "target": "device-node",
            "driver": "uia",
            "fallbackDriver": None,
            "reason": "locator-missing",
        }
    ]


def test_feedback_event_contains_mapper_repair_fields() -> None:
    event = feedback_event(
        event_id="event-001",
        scenario_id="scenario",
        step_id="open-menu",
        action="right_click",
        target="device-node",
        status="dynamic-state-missing",
        reason="context menu item was not mapped",
        requested_mapper_action="capture-context-menu",
    )

    assert event == {
        "eventId": "event-001",
        "severity": "blocking",
        "scenarioId": "scenario",
        "scenarioStepId": "open-menu",
        "action": "right_click",
        "target": "device-node",
        "status": "dynamic-state-missing",
        "reason": "context menu item was not mapped",
        "requestedMapperAction": "capture-context-menu",
        "candidateHints": [],
        "evidence": [],
    }


def test_write_feedback_writes_json_file(tmp_path: Path) -> None:
    output = tmp_path / "nested" / "reports" / "map-feedback.json"
    event = feedback_event(
        event_id="event-001",
        scenario_id="scenario",
        step_id="open-menu",
        action="right_click",
        target="device-node",
        status="dynamic-state-missing",
        reason="context menu item was not mapped",
        requested_mapper_action="capture-context-menu",
    )

    write_feedback(
        output,
        scenario_id="scenario",
        run_id="run-001",
        window_binding_id="binding-001",
        source_hashes={"locators.yaml": "sha256:abc"},
        events=[event],
    )

    raw_payload = output.read_text(encoding="utf-8")
    assert raw_payload.startswith('{\n  "apiVersion"')
    assert raw_payload.endswith("\n}")
    assert '\n  "events": [\n    {\n      "action"' in raw_payload

    payload = json.loads(raw_payload)
    assert payload == {
        "apiVersion": "client-automation-feedback.v1",
        "scenarioId": "scenario",
        "runId": "run-001",
        "windowBindingId": "binding-001",
        "sourceHashes": {"locators.yaml": "sha256:abc"},
        "events": [event],
    }


def test_write_feedback_rejects_non_finite_json(tmp_path: Path) -> None:
    output = tmp_path / "nested" / "reports" / "map-feedback.json"
    event = feedback_event(
        event_id="event-001",
        scenario_id="scenario",
        step_id="open-menu",
        action="right_click",
        target="device-node",
        status="dynamic-state-missing",
        reason="context menu item was not mapped",
        requested_mapper_action="capture-context-menu",
    )
    event["candidateHints"] = [{"confidence": float("nan")}]

    with pytest.raises(ValueError):
        write_feedback(
            output,
            scenario_id="scenario",
            run_id="run-001",
            window_binding_id="binding-001",
            source_hashes={"locators.yaml": "sha256:abc"},
            events=[event],
        )

    assert not output.exists()
    assert not output.parent.exists()
