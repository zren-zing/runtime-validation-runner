from __future__ import annotations

import sys
from pathlib import Path

import pytest


SKILL_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = SKILL_ROOT.parent
for module_name in list(sys.modules):
    if module_name == "scripts" or module_name.startswith("scripts."):
        del sys.modules[module_name]
for skill_name in ("client-automation-testing", "client-automation-mapper", "runtime-validation-runner-v2"):
    skill_path = str(REPO_ROOT / skill_name)
    sys.path[:] = [path for path in sys.path if path != skill_path]
sys.path.insert(0, str(SKILL_ROOT))
from scripts.client_automation_contracts import (
    FlowStepDefinition,
    declared_driver_names,
    driver_supports_action,
    load_locator_set_yaml,
)


def test_right_click_and_double_click_are_uia_only_actions() -> None:
    assert driver_supports_action("uia", "right_click")
    assert driver_supports_action("uia", "double_click")
    assert not driver_supports_action("vision", "right_click")
    assert not driver_supports_action("vision", "double_click")


def test_flow_step_definition_accepts_uia_right_click_and_double_click() -> None:
    right_click = FlowStepDefinition(stepId="open-menu", action="right_click", target="device-node", via="uia")
    double_click = FlowStepDefinition(stepId="open-item", action="double_click", target="device-node", via="uia")

    assert right_click.action == "right_click"
    assert right_click.via == "uia"
    assert double_click.action == "double_click"
    assert double_click.via == "uia"


def test_pointer_is_declared_reviewed_fallback_driver() -> None:
    assert declared_driver_names() == ("uia", "vision", "pointer")


def test_pointer_supports_mutating_actions_but_not_non_mutating_actions() -> None:
    for action in ("click", "fill", "type", "drag", "right_click", "double_click"):
        assert driver_supports_action("pointer", action)

    for action in ("read", "assert", "screenshot", "wait"):
        assert not driver_supports_action("pointer", action)


def test_vision_does_not_support_mutating_pointer_actions() -> None:
    for action in ("click", "fill", "type", "drag", "right_click", "double_click"):
        assert not driver_supports_action("vision", action)


def test_flow_step_definition_accepts_pointer_mutating_fallback() -> None:
    step = FlowStepDefinition(stepId="press", action="click", target="submit-button", fallbackVia="pointer")

    assert step.fallbackVia == "pointer"


def test_flow_step_definition_rejects_pointer_primary_driver() -> None:
    with pytest.raises(ValueError, match="fallback-only"):
        FlowStepDefinition(stepId="press", action="click", target="submit-button", via="pointer")


def test_flow_step_definition_rejects_pointer_non_mutating_fallback() -> None:
    with pytest.raises(ValueError, match="Driver 'pointer' does not support action 'assert'"):
        FlowStepDefinition(stepId="proof", action="assert", target="status-label", fallbackVia="pointer")


def test_locator_set_parses_optional_pointer_lane() -> None:
    locators = load_locator_set_yaml(
        """
apiVersion: client-automation-contracts.v1
kind: LocatorSet
metadata:
  id: locators
locators:
  submit-button:
    uia:
      target: submit-button
      selectors:
        automationId: submit
      reviewState: reviewed
    vision:
      target: submit-button
      selectors:
        text: Submit
      reviewState: reviewed
    pointer:
      target: submit-button
      selectors:
        point: center
      reviewState: reviewed
"""
    )

    pointer = locators.locators["submit-button"].pointer
    assert pointer is not None
    assert pointer.driver == "pointer"
    assert pointer.review_state.value == "reviewed"
