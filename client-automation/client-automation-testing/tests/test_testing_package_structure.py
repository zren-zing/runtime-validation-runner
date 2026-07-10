from __future__ import annotations

import importlib
import sys
from pathlib import Path

import yaml


SKILL_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = SKILL_ROOT.parent
MAPPER_ROOT = REPO_ROOT / "client-automation-mapper"


def _prepare_import_path() -> None:
    for module_name in list(sys.modules):
        if module_name == "scripts" or module_name.startswith("scripts."):
            del sys.modules[module_name]
    for skill_name in ("client-automation-testing", "client-automation-mapper", "runtime-validation-runner-v2"):
        skill_path = str(REPO_ROOT / skill_name)
        sys.path[:] = [path for path in sys.path if path != skill_path]
    sys.path.insert(0, str(SKILL_ROOT))


def test_testing_logic_is_split_into_domain_packages() -> None:
    _prepare_import_path()
    expected_modules = (
        "scripts.testing.selection.scenarios",
        "scripts.testing.execution.fixture",
        "scripts.testing.execution.live",
        "scripts.testing.hygiene.secrets",
    )

    for module_name in expected_modules:
        importlib.import_module(module_name)


def test_scenario_selection_is_not_only_defined_in_cli_wrapper() -> None:
    _prepare_import_path()
    module = importlib.import_module("scripts.testing.selection.scenarios")

    assert callable(module.load_and_compile_selected)
    assert callable(module.scenario_business_domain)


def test_testing_templates_validate_as_starter_root(tmp_path: Path, capsys) -> None:
    _prepare_import_path()
    testing = importlib.import_module("scripts.client_automation_testing")

    root = tmp_path / "automation"
    scenarios = root / "scenarios"
    scenarios.mkdir(parents=True)
    (root / "locators.yaml").write_text(
        (MAPPER_ROOT / "templates" / "locators.yaml").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    (root / "flows.yaml").write_text(
        (MAPPER_ROOT / "templates" / "flows.yaml").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    (scenarios / "smoke.yaml").write_text(
        (SKILL_ROOT / "templates" / "scenario.yaml").read_text(encoding="utf-8"),
        encoding="utf-8",
    )

    exit_code = testing.main(["validate", "--automation-root", str(root), "--all"])

    assert exit_code == 0
    assert yaml.safe_load(capsys.readouterr().out)["status"] == "passed"
