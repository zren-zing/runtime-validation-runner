from __future__ import annotations

import sys
from pathlib import Path


SKILL_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = SKILL_ROOT.parent
for module_name in list(sys.modules):
    if module_name == "scripts" or module_name.startswith("scripts."):
        del sys.modules[module_name]
for skill_name in ("client-automation-testing", "client-automation-mapper", "runtime-validation-runner-v2"):
    skill_path = str(REPO_ROOT / skill_name)
    sys.path[:] = [path for path in sys.path if path != skill_path]
sys.path.insert(0, str(SKILL_ROOT))
from scripts.client_automation_contracts import FlowStepDefinition, driver_supports_action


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
