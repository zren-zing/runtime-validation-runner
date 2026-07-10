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
from scripts.scenario_loader import load_scenario
import scripts.run as run_module


def test_load_scenario_success(tmp_path: Path) -> None:
    scenario_file = tmp_path / "scenario.yaml"
    scenario_file.write_text(
        "\n".join(
            [
                "id: TEMPLATE-LOGIN",
                "name: Login template",
                "timeout_s: 30",
                "steps:",
                "  - action: wait",
                "    seconds: 0.01",
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    scenario = load_scenario(scenario_file)

    assert scenario.scenario_id == "TEMPLATE-LOGIN"
    assert scenario.name == "Login template"
    assert scenario.timeout_s == 30.0
    assert len(scenario.steps) == 1
    assert scenario.steps[0].action == "wait"
    assert scenario.steps[0].params == {"seconds": 0.01}


def test_load_scenario_rejects_missing_id(tmp_path: Path) -> None:
    scenario_file = tmp_path / "bad.yaml"
    scenario_file.write_text(
        "\n".join(
            [
                "name: bad",
                "timeout_s: 10",
                "steps: []",
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="missing required keys: id"):
        load_scenario(scenario_file)


@pytest.mark.parametrize(
    ("template_name", "scenario_id", "expected_actions"),
    [
        (
            "login-template.yaml",
            "TEMPLATE-LOGIN",
            [
                "launch_app",
                "wait_for_window",
                "wait_for_control",
                "fill_login_form",
                "screenshot",
            ],
        ),
        (
            "work-template.yaml",
            "TEMPLATE-WORK",
            [
                "launch_app",
                "wait_for_window",
                "wait_for_control",
                "fill_login_form",
                "solve_captcha",
                "wait_for_page",
                "screenshot",
            ],
        ),
    ],
)
def test_reference_templates_load_with_supported_actions(
    template_name: str,
    scenario_id: str,
    expected_actions: list[str],
) -> None:
    template_path = SKILL_ROOT / "references" / "scenarios" / template_name

    scenario = load_scenario(template_path)

    assert scenario.scenario_id == scenario_id
    assert [step.action for step in scenario.steps] == expected_actions


def test_reference_runtime_config_loads_accessible_names() -> None:
    config_path = SKILL_ROOT / "references" / "config" / "runtime-validation.example.yaml"

    runtime_config = run_module._load_runtime_config(config_path)
    accessible_names = run_module._read_accessible_names_config(runtime_config)

    assert accessible_names["login.username.input"] == "Login username input"
    assert accessible_names["work.main.content"] == "Work main content"


def test_accessible_contract_documents_client_exposure_and_actions() -> None:
    contract_path = SKILL_ROOT / "references" / "ACCESSIBLE.md"
    contract = contract_path.read_text(encoding="utf-8")

    assert "AutomationId" in contract
    assert "accessible_names" in contract
    assert "Supported Operations" in contract
    assert "Supported Assertions" in contract

