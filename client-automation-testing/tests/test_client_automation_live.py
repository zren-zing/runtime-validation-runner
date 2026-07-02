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


class FakeControl:
    def __init__(
        self,
        *,
        automation_id: str | None = None,
        name: str | None = None,
        control_type: str | None = None,
        children: tuple["FakeControl", ...] = (),
        value_pattern: FakeValuePattern | None = None,
    ) -> None:
        self.AutomationId = automation_id
        self.Name = name
        self.ControlTypeName = control_type
        self.children = children
        self.clicks: list[bool] = []
        self.right_clicks: list[bool] = []
        self.double_clicks: list[bool] = []
        self.value_pattern = value_pattern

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


def test_execute_live_steps_records_right_click_physical_input_metadata() -> None:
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

    assert payload["physicalInput"] == {
        "used": False,
        "required": True,
        "reason": "uia-action-unsupported",
        "action": "right_click",
        "target": "device-node",
        "windowBindingId": "binding-001",
        "idleState": "idle",
        "userApprovalRequired": False,
        "userApprovalObtained": False,
    }
    assert payload["status"] == "failed-coverage"
    assert payload["feedbackEvents"][0]["status"] == "physical-input-required"
    assert driver.actions == []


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


def test_execute_live_steps_records_physical_input_approval_required() -> None:
    driver = FakeLiveDriver()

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
    assert driver.actions == []


def test_uia_live_driver_matches_automation_id_and_clicks() -> None:
    target = FakeControl(automation_id="submit")
    root = FakeControl(children=(target,))
    driver = live_module.UiaLiveDriver(root=root)

    result = driver.perform(_uia_step(selectors={"automationId": "submit"}))

    assert result == {"status": "passed"}
    assert target.clicks == [False]


def test_uia_live_driver_recurses_into_child_controls() -> None:
    target = FakeControl(automation_id="nested-submit", name="Submit")
    root = FakeControl(children=(FakeControl(children=(target,)),))
    driver = live_module.UiaLiveDriver(root=root)

    result = driver.perform(_uia_step(selectors={"automationId": "nested-submit", "name": "Submit"}))

    assert result == {"status": "passed"}
    assert target.clicks == [False]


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


def test_uia_live_driver_right_click_is_not_executed() -> None:
    target = FakeControl(automation_id="submit")
    driver = live_module.UiaLiveDriver(root=target)

    result = driver.perform(_uia_step(action="right_click", selectors={"automationId": "submit"}))

    assert result["status"] == "failed"
    assert result["feedbackStatus"] == "uia-action-unsupported"
    assert target.clicks == []
    assert target.right_clicks == []


def test_uia_live_driver_double_click_is_not_executed() -> None:
    target = FakeControl(automation_id="submit")
    driver = live_module.UiaLiveDriver(root=target)

    result = driver.perform(_uia_step(action="double_click", selectors={"automationId": "submit"}))

    assert result["status"] == "failed"
    assert result["feedbackStatus"] == "uia-action-unsupported"
    assert target.clicks == []
    assert target.double_clicks == []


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
