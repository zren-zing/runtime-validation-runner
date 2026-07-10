from __future__ import annotations

import importlib
import sys
from pathlib import Path

import yaml


SKILL_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = SKILL_ROOT.parent
TESTING_ROOT = REPO_ROOT / "client-automation-testing"


def _prepare_import_path() -> None:
    for module_name in list(sys.modules):
        if module_name == "scripts" or module_name.startswith("scripts."):
            del sys.modules[module_name]
    for skill_name in ("client-automation-testing", "client-automation-mapper", "runtime-validation-runner-v2"):
        skill_path = str(REPO_ROOT / skill_name)
        sys.path[:] = [path for path in sys.path if path != skill_path]
    sys.path.insert(0, str(SKILL_ROOT))


def test_mapper_logic_is_split_into_domain_packages() -> None:
    _prepare_import_path()
    expected_modules = (
        "scripts.mapper.inference.business",
        "scripts.mapper.discovery.uia",
        "scripts.mapper.discovery.vision",
        "scripts.mapper.hygiene.evidence",
    )

    for module_name in expected_modules:
        importlib.import_module(module_name)


def test_business_inference_is_not_only_defined_in_cli_wrapper() -> None:
    _prepare_import_path()
    module = importlib.import_module("scripts.mapper.business_inference")

    assert callable(module.infer_business_payload)
    assert callable(module.infer_business_candidates)


def test_mapper_templates_validate_as_starter_root(tmp_path: Path, capsys) -> None:
    _prepare_import_path()
    mapper = importlib.import_module("scripts.client_automation_mapper")

    root = tmp_path / "automation"
    scenarios = root / "scenarios"
    scenarios.mkdir(parents=True)
    (root / "locators.yaml").write_text(
        (SKILL_ROOT / "templates" / "locators.yaml").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    (root / "flows.yaml").write_text(
        (SKILL_ROOT / "templates" / "flows.yaml").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    (scenarios / "smoke.yaml").write_text(
        (TESTING_ROOT / "templates" / "scenario.yaml").read_text(encoding="utf-8"),
        encoding="utf-8",
    )

    exit_code = mapper.main(["validate", "--automation-root", str(root), "--all", "--ci"])

    assert exit_code == 0
    assert yaml.safe_load(capsys.readouterr().out)["status"] == "passed"


def test_mapper_locator_template_uses_live_supported_selectors() -> None:
    _prepare_import_path()
    sys.path.insert(0, str(TESTING_ROOT))
    live = importlib.import_module("scripts.client_automation_live")

    payload = yaml.safe_load((SKILL_ROOT / "templates" / "locators.yaml").read_text(encoding="utf-8"))
    selectors = payload["locators"]["main-content"]["uia"]["selectors"]

    assert set(selectors).issubset(live.UiaLiveDriver._SUPPORTED_SELECTORS)
