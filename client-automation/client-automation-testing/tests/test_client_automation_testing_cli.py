from __future__ import annotations

import argparse
import importlib
import json
import subprocess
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
from scripts.client_automation_testing import main


def _reload_testing_module():
    for module_name in list(sys.modules):
        if module_name == "scripts" or module_name.startswith("scripts."):
            del sys.modules[module_name]
    for skill_name in ("client-automation-testing", "client-automation-mapper", "runtime-validation-runner-v2"):
        skill_path = str(REPO_ROOT / skill_name)
        sys.path[:] = [path for path in sys.path if path != skill_path]
    sys.path.insert(0, str(SKILL_ROOT))
    return importlib.import_module("scripts.client_automation_testing")


def test_validate_passes_for_all_scenarios(tmp_path: Path, capsys) -> None:
    root = _automation_root(tmp_path)

    exit_code = main(["validate", "--automation-root", str(root), "--all"])

    assert exit_code == 0
    payload = _stdout_json(capsys)
    assert payload["status"] == "passed"
    assert payload["command"] == "validate"
    assert payload["scenario_count"] == 1
    assert payload["error_count"] == 0


def test_validate_fails_for_missing_required_file(tmp_path: Path, capsys) -> None:
    root = _automation_root(tmp_path)
    (root / "flows.yaml").unlink()

    exit_code = main(["validate", "--automation-root", str(root), "--all"])

    assert exit_code == 1
    payload = _stdout_json(capsys)
    assert payload["status"] == "failed"
    assert payload["command"] == "validate"
    assert payload["errors"]
    assert "flows.yaml" in payload["errors"][0]["message"]


def test_compile_filters_scenarios_by_business_domain(tmp_path: Path, capsys) -> None:
    root = _automation_root(tmp_path)
    _write(
        root / "scenarios" / "domain-a.yaml",
        _scenario_yaml(scenario_id="domain-a-smoke", business_domain="domain-a"),
    )
    _write(
        root / "scenarios" / "domain-b.yaml",
        _scenario_yaml(scenario_id="domain-b-smoke", business_domain="domain-b"),
    )

    exit_code = main(
        [
            "compile",
            "--automation-root",
            str(root),
            "--all",
            "--business-domain",
            "domain-a",
        ]
    )

    assert exit_code == 0
    payload = _stdout_json(capsys)
    assert payload["command"] == "compile"
    assert payload["status"] == "passed"
    assert payload["scenarioId"] == "domain-a-smoke"
    assert payload["businessDomain"] == "domain-a"


def test_compile_business_domain_reports_no_matching_scenarios(tmp_path: Path, capsys) -> None:
    root = _automation_root(tmp_path)
    _write(root / "scenarios" / "domain-b.yaml", _scenario_yaml(scenario_id="domain-b-smoke", business_domain="domain-b"))

    exit_code = main(
        [
            "compile",
            "--automation-root",
            str(root),
            "--all",
            "--business-domain",
            "domain-a",
        ]
    )

    assert exit_code == 1
    payload = _stdout_json(capsys)
    assert payload["status"] == "failed"
    assert payload["errors"] == [
        {
            "path": "business-domain",
            "message": "no scenarios matched business domain 'domain-a'",
        }
    ]


def test_run_selects_single_scenario_by_business_domain(tmp_path: Path, capsys) -> None:
    root = _automation_root(tmp_path)
    _write(
        root / "scenarios" / "domain-a.yaml",
        _scenario_yaml(scenario_id="domain-a-smoke", business_domain="domain-a"),
    )
    _write(
        root / "scenarios" / "domain-b.yaml",
        _scenario_yaml(scenario_id="domain-b-smoke", business_domain="domain-b"),
    )

    exit_code = main(
        [
            "run",
            "--automation-root",
            str(root),
            "--business-domain",
            "domain-a",
            "--environment",
            "local",
            "--fixture",
            '{"steps": {}}',
        ]
    )

    assert exit_code == 0
    payload = _stdout_json(capsys)
    assert payload["command"] == "run"
    assert payload["scenarioId"] == "domain-a-smoke"
    assert payload["ciVerdict"] == "pass"


def test_validate_ci_without_snapshot_exits_structured_stale_error(tmp_path: Path, capsys) -> None:
    root = _automation_root(tmp_path)

    exit_code = main(["validate", "--automation-root", str(root), "--all", "--ci"])

    assert exit_code == 2
    payload = _stdout_json(capsys)
    assert payload["status"] == "failed"
    assert payload["command"] == "validate"
    assert payload["error_count"] == 1
    assert "coverage snapshot" in payload["errors"][0]["message"]


def test_validate_with_fresh_coverage_snapshot_passes(tmp_path: Path, capsys) -> None:
    root = _automation_root(tmp_path)
    snapshot = _fresh_coverage_snapshot(root, tmp_path, capsys)

    exit_code = main(["validate", "--automation-root", str(root), "--all", "--coverage-snapshot", str(snapshot)])

    assert exit_code == 0
    payload = _stdout_json(capsys)
    assert payload["status"] == "passed"
    assert payload["error_count"] == 0


def test_validate_stale_coverage_snapshot_source_hashes_exits_structured_error(tmp_path: Path, capsys) -> None:
    root = _automation_root(tmp_path)
    snapshot = _fresh_coverage_snapshot(root, tmp_path, capsys)
    payload = json.loads(snapshot.read_text(encoding="utf-8"))
    payload["sourceHashes"] = {**payload["sourceHashes"], "flows.yaml": "sha256:stale"}
    _write_json(snapshot, payload)

    exit_code = main(["validate", "--automation-root", str(root), "--all", "--coverage-snapshot", str(snapshot)])

    assert exit_code == 2
    payload = _stdout_json(capsys)
    assert payload["status"] == "failed"
    assert payload["command"] == "validate"
    assert payload["error_count"] == 1
    assert "sourceHashes" in payload["errors"][0]["message"]


def test_validate_stale_coverage_snapshot_variant_profile_exits_structured_error(tmp_path: Path, capsys) -> None:
    root = _automation_root(tmp_path)
    snapshot = _fresh_coverage_snapshot(root, tmp_path, capsys)
    payload = json.loads(snapshot.read_text(encoding="utf-8"))
    payload["variantProfile"] = "expanded"
    _write_json(snapshot, payload)

    exit_code = main(["validate", "--automation-root", str(root), "--all", "--coverage-snapshot", str(snapshot)])

    assert exit_code == 2
    payload = _stdout_json(capsys)
    assert payload["status"] == "failed"
    assert payload["command"] == "validate"
    assert payload["error_count"] == 1
    assert "variantProfile" in payload["errors"][0]["message"]


def test_validate_coverage_snapshot_variant_profile_must_match_every_scenario(tmp_path: Path, capsys) -> None:
    root = _automation_root(tmp_path)
    _write(
        root / "scenarios" / "settings.yaml",
        _scenario_yaml(scenario_id="settings", variant_profile="expanded"),
    )
    snapshot = _fresh_coverage_snapshot(root, tmp_path, capsys)
    payload = json.loads(snapshot.read_text(encoding="utf-8"))
    payload["variantProfile"] = "compact"
    _write_json(snapshot, payload)

    exit_code = main(["validate", "--automation-root", str(root), "--all", "--coverage-snapshot", str(snapshot)])

    assert exit_code == 2
    payload = _stdout_json(capsys)
    assert payload["status"] == "failed"
    assert payload["command"] == "validate"
    assert payload["error_count"] == 1
    assert "variantProfile" in payload["errors"][0]["message"]


def test_validate_with_fresh_multi_scenario_coverage_snapshot_passes(tmp_path: Path, capsys) -> None:
    root = _automation_root(tmp_path)
    _write(root / "scenarios" / "settings.yaml", _scenario_yaml(scenario_id="settings"))
    snapshot = _fresh_multi_scenario_coverage_snapshot(root, tmp_path, capsys)

    exit_code = main(["validate", "--automation-root", str(root), "--all", "--coverage-snapshot", str(snapshot)])

    assert exit_code == 0
    payload = _stdout_json(capsys)
    assert payload["status"] == "passed"
    assert payload["error_count"] == 0


def test_validate_multi_scenario_top_level_only_variant_profile_exits_structured_error(
    tmp_path: Path,
    capsys,
) -> None:
    root = _automation_root(tmp_path)
    _write(root / "scenarios" / "settings.yaml", _scenario_yaml(scenario_id="settings"))
    snapshot = _fresh_coverage_snapshot(root, tmp_path, capsys)

    exit_code = main(["validate", "--automation-root", str(root), "--all", "--coverage-snapshot", str(snapshot)])

    assert exit_code == 2
    payload = _stdout_json(capsys)
    assert payload["status"] == "failed"
    assert payload["command"] == "validate"
    assert payload["error_count"] == 1
    assert "variantProfile" in payload["errors"][0]["message"]


def test_validate_multi_scenario_coverage_snapshot_junk_scenario_entry_exits_structured_error(
    tmp_path: Path,
    capsys,
) -> None:
    root = _automation_root(tmp_path)
    _write(root / "scenarios" / "settings.yaml", _scenario_yaml(scenario_id="settings"))
    snapshot = _fresh_multi_scenario_coverage_snapshot(root, tmp_path, capsys)
    payload = json.loads(snapshot.read_text(encoding="utf-8"))
    payload["scenarios"] = [*payload["scenarios"], "junk"]
    _write_json(snapshot, payload)

    exit_code = main(["validate", "--automation-root", str(root), "--all", "--coverage-snapshot", str(snapshot)])

    assert exit_code == 2
    payload = _stdout_json(capsys)
    assert payload["status"] == "failed"
    assert payload["command"] == "validate"
    assert payload["error_count"] == 1
    assert "variantProfile" in payload["errors"][0]["message"]


def test_validate_multi_scenario_coverage_snapshot_non_list_scenarios_exits_structured_error(
    tmp_path: Path,
    capsys,
) -> None:
    root = _automation_root(tmp_path)
    _write(root / "scenarios" / "settings.yaml", _scenario_yaml(scenario_id="settings"))
    snapshot = _fresh_multi_scenario_coverage_snapshot(root, tmp_path, capsys)
    payload = json.loads(snapshot.read_text(encoding="utf-8"))
    payload["scenarios"] = {}
    _write_json(snapshot, payload)

    exit_code = main(["validate", "--automation-root", str(root), "--all", "--coverage-snapshot", str(snapshot)])

    assert exit_code == 2
    payload = _stdout_json(capsys)
    assert payload["status"] == "failed"
    assert payload["command"] == "validate"
    assert payload["error_count"] == 1
    assert "variantProfile" in payload["errors"][0]["message"]


def test_validate_multi_scenario_coverage_snapshot_duplicate_scenario_id_exits_structured_error(
    tmp_path: Path,
    capsys,
) -> None:
    root = _automation_root(tmp_path)
    _write(root / "scenarios" / "settings.yaml", _scenario_yaml(scenario_id="settings"))
    snapshot = _fresh_multi_scenario_coverage_snapshot(root, tmp_path, capsys)
    payload = json.loads(snapshot.read_text(encoding="utf-8"))
    payload["scenarios"] = [
        payload["scenarios"][0],
        {**payload["scenarios"][1], "scenarioId": payload["scenarios"][0]["scenarioId"]},
    ]
    _write_json(snapshot, payload)

    exit_code = main(["validate", "--automation-root", str(root), "--all", "--coverage-snapshot", str(snapshot)])

    assert exit_code == 2
    payload = _stdout_json(capsys)
    assert payload["status"] == "failed"
    assert payload["command"] == "validate"
    assert payload["error_count"] == 1
    assert "variantProfile" in payload["errors"][0]["message"]


def test_validate_multi_scenario_coverage_snapshot_missing_scenario_id_exits_structured_error(
    tmp_path: Path,
    capsys,
) -> None:
    root = _automation_root(tmp_path)
    _write(root / "scenarios" / "settings.yaml", _scenario_yaml(scenario_id="settings"))
    snapshot = _fresh_multi_scenario_coverage_snapshot(root, tmp_path, capsys)
    payload = json.loads(snapshot.read_text(encoding="utf-8"))
    del payload["scenarios"][0]["scenarioId"]
    _write_json(snapshot, payload)

    exit_code = main(["validate", "--automation-root", str(root), "--all", "--coverage-snapshot", str(snapshot)])

    assert exit_code == 2
    payload = _stdout_json(capsys)
    assert payload["status"] == "failed"
    assert payload["command"] == "validate"
    assert payload["error_count"] == 1
    assert "variantProfile" in payload["errors"][0]["message"]


def test_validate_multi_scenario_coverage_snapshot_non_string_scenario_id_exits_structured_error(
    tmp_path: Path,
    capsys,
) -> None:
    root = _automation_root(tmp_path)
    _write(root / "scenarios" / "settings.yaml", _scenario_yaml(scenario_id="settings"))
    snapshot = _fresh_multi_scenario_coverage_snapshot(root, tmp_path, capsys)
    payload = json.loads(snapshot.read_text(encoding="utf-8"))
    payload["scenarios"][0]["scenarioId"] = 42
    _write_json(snapshot, payload)

    exit_code = main(["validate", "--automation-root", str(root), "--all", "--coverage-snapshot", str(snapshot)])

    assert exit_code == 2
    payload = _stdout_json(capsys)
    assert payload["status"] == "failed"
    assert payload["command"] == "validate"
    assert payload["error_count"] == 1
    assert "variantProfile" in payload["errors"][0]["message"]


def test_validate_multi_scenario_coverage_snapshot_missing_variant_profile_exits_structured_error(
    tmp_path: Path,
    capsys,
) -> None:
    root = _automation_root(tmp_path)
    _write(root / "scenarios" / "settings.yaml", _scenario_yaml(scenario_id="settings"))
    snapshot = _fresh_multi_scenario_coverage_snapshot(root, tmp_path, capsys)
    payload = json.loads(snapshot.read_text(encoding="utf-8"))
    del payload["scenarios"][0]["variantProfile"]
    _write_json(snapshot, payload)

    exit_code = main(["validate", "--automation-root", str(root), "--all", "--coverage-snapshot", str(snapshot)])

    assert exit_code == 2
    payload = _stdout_json(capsys)
    assert payload["status"] == "failed"
    assert payload["command"] == "validate"
    assert payload["error_count"] == 1
    assert "variantProfile" in payload["errors"][0]["message"]


def test_validate_multi_scenario_coverage_snapshot_non_string_variant_profile_exits_structured_error(
    tmp_path: Path,
    capsys,
) -> None:
    root = _automation_root(tmp_path)
    _write(root / "scenarios" / "settings.yaml", _scenario_yaml(scenario_id="settings"))
    snapshot = _fresh_multi_scenario_coverage_snapshot(root, tmp_path, capsys)
    payload = json.loads(snapshot.read_text(encoding="utf-8"))
    payload["scenarios"][0]["variantProfile"] = 42
    _write_json(snapshot, payload)

    exit_code = main(["validate", "--automation-root", str(root), "--all", "--coverage-snapshot", str(snapshot)])

    assert exit_code == 2
    payload = _stdout_json(capsys)
    assert payload["status"] == "failed"
    assert payload["command"] == "validate"
    assert payload["error_count"] == 1
    assert "variantProfile" in payload["errors"][0]["message"]


def test_validate_errors_with_ci_and_missing_coverage_snapshot_exit_validation_error(
    tmp_path: Path,
    capsys,
) -> None:
    root = _automation_root(tmp_path)
    _write(
        root / "scenarios" / "login.yaml",
        _scenario_yaml(
            steps="""
- stepId: missing-target
  action: click
  target: missing-target
""",
        ),
    )
    snapshot = tmp_path / "missing-snapshot.json"

    exit_code = main(
        [
            "validate",
            "--automation-root",
            str(root),
            "--all",
            "--ci",
            "--coverage-snapshot",
            str(snapshot),
        ]
    )

    assert exit_code == 1
    payload = _stdout_json(capsys)
    assert payload["status"] == "failed"
    assert payload["command"] == "validate"
    assert payload["error_count"] == 1
    assert "Missing target locator 'missing-target'" in payload["errors"][0]["message"]
    assert "coverage snapshot" not in json.dumps(payload)
    assert str(snapshot) not in json.dumps(payload)


def test_validate_missing_coverage_snapshot_exits_structured_config_error(tmp_path: Path, capsys) -> None:
    root = _automation_root(tmp_path)
    snapshot = tmp_path / "missing-snapshot.json"

    exit_code = main(["validate", "--automation-root", str(root), "--all", "--coverage-snapshot", str(snapshot)])

    assert exit_code == 2
    payload = _stdout_json(capsys)
    assert payload["status"] == "failed"
    assert payload["command"] == "validate"
    assert payload["error_count"] == 1
    assert payload["errors"][0]["path"] == str(snapshot)
    assert "missing" in payload["errors"][0]["message"]


def test_validate_invalid_utf8_coverage_snapshot_exits_structured_error(tmp_path: Path, capsys) -> None:
    root = _automation_root(tmp_path)
    snapshot = tmp_path / "coverage-snapshot.json"
    snapshot.write_bytes(b"\xff\xfe\xfa")

    exit_code = main(["validate", "--automation-root", str(root), "--all", "--coverage-snapshot", str(snapshot)])

    assert exit_code == 2
    payload = _stdout_json(capsys)
    assert payload["status"] == "failed"
    assert payload["command"] == "validate"
    assert payload["error_count"] == 1
    assert payload["errors"][0]["path"] == str(snapshot)
    assert "encoding" in payload["errors"][0]["message"]


def test_validate_invalid_json_coverage_snapshot_exits_structured_error(tmp_path: Path, capsys) -> None:
    root = _automation_root(tmp_path)
    snapshot = tmp_path / "coverage-snapshot.json"
    _write(snapshot, "{invalid")

    exit_code = main(["validate", "--automation-root", str(root), "--all", "--coverage-snapshot", str(snapshot)])

    assert exit_code == 2
    payload = _stdout_json(capsys)
    assert payload["status"] == "failed"
    assert payload["command"] == "validate"
    assert payload["error_count"] == 1
    assert payload["errors"][0]["path"] == str(snapshot)
    assert "JSON" in payload["errors"][0]["message"]


def test_validate_non_object_coverage_snapshot_exits_structured_error(tmp_path: Path, capsys) -> None:
    root = _automation_root(tmp_path)
    snapshot = tmp_path / "coverage-snapshot.json"
    _write(snapshot, "[]")

    exit_code = main(["validate", "--automation-root", str(root), "--all", "--coverage-snapshot", str(snapshot)])

    assert exit_code == 2
    payload = _stdout_json(capsys)
    assert payload["status"] == "failed"
    assert payload["command"] == "validate"
    assert payload["error_count"] == 1
    assert payload["errors"][0]["path"] == str(snapshot)
    assert "object" in payload["errors"][0]["message"]


def test_compile_emits_ir_to_stdout(tmp_path: Path, capsys) -> None:
    root = _automation_root(tmp_path)

    exit_code = main(["compile", "--automation-root", str(root), "--scenario", str(root / "scenarios" / "login.yaml")])

    assert exit_code == 0
    payload = _stdout_json(capsys)
    assert payload["status"] == "passed"
    assert payload["command"] == "compile"
    assert payload["scenarioId"] == "login"
    assert payload["variantProfile"] == "compact"
    assert payload["steps"] == [
        {
            "stepId": "start",
            "action": "wait",
            "target": None,
            "via": "uia",
            "fallbackVia": None,
        },
        {
            "stepId": "press",
            "action": "click",
            "target": "submit-button",
            "via": "uia",
            "fallbackVia": None,
        },
    ]
    assert set(payload["sourceHashes"]) == {"flows.yaml", "locators.yaml", "scenarios/login.yaml"}


def test_compile_writes_ir_to_output_file(tmp_path: Path, capsys) -> None:
    root = _automation_root(tmp_path)
    output = tmp_path / "ir.json"

    exit_code = main(["compile", "--automation-root", str(root), "--all", "--output", str(output)])

    assert exit_code == 0
    assert capsys.readouterr().out == ""
    payload = json.loads(output.read_text(encoding="utf-8"))
    assert payload["status"] == "passed"
    assert payload["scenarioId"] == "login"


def test_compile_writes_ir_to_nested_output_file(tmp_path: Path, capsys) -> None:
    root = _automation_root(tmp_path)
    output = tmp_path / "nested" / "reports" / "ir.json"

    exit_code = main(["compile", "--automation-root", str(root), "--all", "--output", str(output)])

    assert exit_code == 0
    assert capsys.readouterr().out == ""
    payload = json.loads(output.read_text(encoding="utf-8"))
    assert payload["status"] == "passed"
    assert payload["scenarioId"] == "login"


def test_compile_fails_for_missing_target_and_flow(tmp_path: Path, capsys) -> None:
    root = _automation_root(tmp_path)
    _write(
        root / "scenarios" / "login.yaml",
        _scenario_yaml(
            steps="""
- stepId: missing-flow
  action: run_flow
  flow: missing
- stepId: missing-target
  action: click
  target: missing-target
""",
        ),
    )

    exit_code = main(["compile", "--automation-root", str(root), "--all"])

    assert exit_code == 1
    payload = _stdout_json(capsys)
    assert payload["status"] == "failed"
    assert payload["command"] == "compile"
    assert payload["errors"]
    messages = "\n".join(error["message"] for error in payload["errors"])
    assert "Missing flow 'missing'" in messages
    assert "Missing target locator 'missing-target'" in messages


def test_run_uia_only_success_emits_result_to_stdout(tmp_path: Path, capsys) -> None:
    root = _automation_root(tmp_path)

    exit_code = main(
        [
            "run",
            "--automation-root",
            str(root),
            "--scenario",
            str(root / "scenarios" / "login.yaml"),
            "--environment",
            "local",
        ]
    )

    assert exit_code == 0
    payload = _stdout_json(capsys)
    assert payload["apiVersion"] == "client-automation-contracts.v1"
    assert payload["command"] == "run"
    assert payload["scenarioId"] == "login"
    assert payload["environment"] == "local"
    assert payload["status"] == "passed"
    assert payload["executionStatus"] == "passed"
    assert payload["automationHealth"] == "healthy"
    assert payload["ciVerdict"] == "pass"
    assert [step["status"] for step in payload["steps"]] == ["passed", "passed"]
    assert payload["fallbacks"] == []
    assert payload["coverageGaps"] == []
    assert payload["artifacts"] == []
    assert payload["diagnostics"]
    assert payload["redaction"] == {"enabled": True, "ruleset": "client-automation-contracts.v1"}


def test_run_writes_result_json_to_output_dir(tmp_path: Path, capsys) -> None:
    root = _automation_root(tmp_path)
    output_dir = tmp_path / "reports"

    exit_code = main(
        [
            "run",
            "--automation-root",
            str(root),
            "--scenario",
            str(root / "scenarios" / "login.yaml"),
            "--environment",
            "local",
            "--output-dir",
            str(output_dir),
        ]
    )

    assert exit_code == 0
    assert capsys.readouterr().out == ""
    payload = json.loads((output_dir / "result.json").read_text(encoding="utf-8"))
    assert payload["status"] == "passed"
    assert payload["command"] == "run"


def test_run_output_write_failure_exits_structured_config_error(tmp_path: Path, capsys) -> None:
    root = _automation_root(tmp_path)
    output_dir = tmp_path / "not-a-directory"
    output_dir.write_text("occupied", encoding="utf-8")

    exit_code = main(
        [
            "run",
            "--automation-root",
            str(root),
            "--scenario",
            str(root / "scenarios" / "login.yaml"),
            "--environment",
            "local",
            "--output-dir",
            str(output_dir),
        ]
    )

    assert exit_code == 2
    payload = _stdout_json(capsys)
    assert payload["status"] == "failed"
    assert payload["command"] == "run"
    assert payload["config_error"]["path"].endswith("result.json")


def test_run_live_writes_feedback_output_for_missing_live_target(tmp_path: Path, capsys, monkeypatch) -> None:
    root = _automation_root(tmp_path)
    feedback = tmp_path / "map-feedback.json"

    class FakeDriver:
        def perform(self, step):
            return {
                "status": "failed",
                "reason": "target was not present",
                "feedbackStatus": "locator-missing",
                "requestedMapperAction": "capture-state",
            }

    testing_module = _reload_testing_module()
    monkeypatch.setattr(testing_module, "_live_driver_from_args", lambda args: FakeDriver())

    exit_code = testing_module.main(
        [
            "run",
            "--automation-root",
            str(root),
            "--scenario",
            str(root / "scenarios" / "login.yaml"),
            "--environment",
            "local",
            "--live",
            "--window-binding-id",
            "binding-001",
            "--feedback-output",
            str(feedback),
        ]
    )

    payload = _stdout_json(capsys)
    feedback_payload = json.loads(feedback.read_text(encoding="utf-8"))
    assert exit_code == 1
    assert payload["mode"] == "live"
    assert payload["status"] == "failed-coverage"
    assert feedback_payload["scenarioId"] == "login"
    assert feedback_payload["runId"] == payload["runId"]
    assert feedback_payload["windowBindingId"] == "binding-001"
    assert feedback_payload["sourceHashes"] == payload["diagnostics"]["sourceHashes"]
    assert feedback_payload["events"][0]["status"] == "locator-missing"


def test_run_live_pass_path_exits_zero(tmp_path: Path, capsys, monkeypatch) -> None:
    root = _automation_root(tmp_path)

    class FakeDriver:
        def perform(self, step):
            return {"status": "passed"}

    testing_module = _reload_testing_module()
    monkeypatch.setattr(testing_module, "_live_driver_from_args", lambda args: FakeDriver())

    exit_code = testing_module.main(
        [
            "run",
            "--automation-root",
            str(root),
            "--scenario",
            str(root / "scenarios" / "login.yaml"),
            "--environment",
            "local",
            "--live",
        ]
    )

    payload = _stdout_json(capsys)
    assert exit_code == 0
    assert payload["mode"] == "live"
    assert payload["status"] == "passed"
    assert payload["ciVerdict"] == "pass"
    assert payload["feedbackEvents"] == []


def test_live_driver_from_pid_window_binding_uses_uia_driver(monkeypatch) -> None:
    testing_module = _reload_testing_module()
    created: dict[str, object] = {}

    class FakeUiaDriver:
        def __init__(self, *, root_provider=None, root=None):
            created["root"] = root
            created["root_provider"] = root_provider

    monkeypatch.setattr(testing_module, "UiaLiveDriver", FakeUiaDriver)
    monkeypatch.setattr(testing_module, "_uia_root_for_pid", lambda pid: f"root-{pid}")

    driver = testing_module._live_driver_from_args(
        argparse.Namespace(window_binding_id="pid-28800")
    )

    assert isinstance(driver, FakeUiaDriver)
    assert created["root"] is None
    assert created["root_provider"]() == "root-28800"


def test_run_live_compile_failure_returns_live_envelope_without_driver(
    tmp_path: Path,
    capsys,
    monkeypatch,
) -> None:
    root = _automation_root(tmp_path)
    (root / "flows.yaml").unlink()

    testing_module = _reload_testing_module()

    def fail_if_driver_requested(args):
        raise AssertionError("live driver should not be created for compile failures")

    monkeypatch.setattr(testing_module, "_live_driver_from_args", fail_if_driver_requested)

    exit_code = testing_module.main(
        [
            "run",
            "--automation-root",
            str(root),
            "--scenario",
            str(root / "scenarios" / "login.yaml"),
            "--environment",
            "local",
            "--live",
            "--window-binding-id",
            "binding-001",
        ]
    )

    assert exit_code == 1
    payload = _stdout_json(capsys)
    assert payload["status"] == "failed"
    assert payload["mode"] == "live"
    assert payload["windowBindingId"] == "binding-001"
    assert payload["physicalInput"] == {"used": False}
    assert payload["feedbackEvents"] == []
    assert payload["diagnostics"]["errors"]
    from scripts.client_automation_live import _run_id as live_run_id

    assert payload["runId"] == live_run_id("login", "local", payload["diagnostics"]["sourceHashes"])


def test_run_live_missing_runtime_config_exits_config_error_with_live_envelope(tmp_path: Path, capsys) -> None:
    root = _automation_root(tmp_path)

    exit_code = main(
        [
            "run",
            "--automation-root",
            str(root),
            "--scenario",
            str(root / "scenarios" / "login.yaml"),
            "--environment",
            "local",
            "--live",
            "--window-binding-id",
            "binding-001",
            "--runtime-config",
            str(tmp_path / "missing.yaml"),
        ]
    )

    assert exit_code == 2
    payload = _stdout_json(capsys)
    assert payload["status"] == "failed"
    assert payload["command"] == "run"
    assert payload["mode"] == "live"
    assert payload["windowBindingId"] == "binding-001"
    assert payload["physicalInput"] == {"used": False}
    assert payload["feedbackEvents"] == []
    assert payload["config_error"]["path"].endswith("missing.yaml")
    assert "missing" in payload["config_error"]["message"]


def test_run_live_feedback_write_failure_exits_structured_config_error(
    tmp_path: Path,
    capsys,
    monkeypatch,
) -> None:
    root = _automation_root(tmp_path)
    feedback = tmp_path / "map-feedback.json"

    class FakeDriver:
        def perform(self, step):
            return {
                "status": "failed",
                "reason": "target was not present",
                "feedbackStatus": "locator-missing",
                "requestedMapperAction": "capture-state",
            }

    testing_module = _reload_testing_module()

    def fail_write_feedback(*args, **kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(testing_module, "_live_driver_from_args", lambda args: FakeDriver())
    monkeypatch.setattr(testing_module, "write_feedback", fail_write_feedback)

    exit_code = testing_module.main(
        [
            "run",
            "--automation-root",
            str(root),
            "--scenario",
            str(root / "scenarios" / "login.yaml"),
            "--environment",
            "local",
            "--live",
            "--window-binding-id",
            "binding-001",
            "--feedback-output",
            str(feedback),
        ]
    )

    assert exit_code == 2
    payload = _stdout_json(capsys)
    assert payload["status"] == "failed"
    assert payload["command"] == "run"
    assert payload["mode"] == "live"
    assert payload["windowBindingId"] == "binding-001"
    assert payload["physicalInput"] == {"used": False}
    assert payload["feedbackEvents"] == []
    assert payload["config_error"]["path"] == str(feedback)
    assert payload["config_error"]["message"] == "failed to write feedback: disk full"


def test_run_missing_runtime_config_exits_structured_config_error(tmp_path: Path, capsys) -> None:
    root = _automation_root(tmp_path)

    exit_code = main(
        [
            "run",
            "--automation-root",
            str(root),
            "--scenario",
            str(root / "scenarios" / "login.yaml"),
            "--environment",
            "local",
            "--runtime-config",
            str(tmp_path / "missing.yaml"),
        ]
    )

    assert exit_code == 2
    payload = _stdout_json(capsys)
    assert payload["status"] == "failed"
    assert payload["command"] == "run"
    assert payload["config_error"]["path"].endswith("missing.yaml")
    assert "missing" in payload["config_error"]["message"]


def test_run_invalid_runtime_config_exits_structured_config_error(tmp_path: Path, capsys) -> None:
    root = _automation_root(tmp_path)
    config = tmp_path / "runtime.yaml"
    _write(config, "- not\n- an\n- object\n")

    exit_code = main(
        [
            "run",
            "--automation-root",
            str(root),
            "--scenario",
            str(root / "scenarios" / "login.yaml"),
            "--environment",
            "local",
            "--runtime-config",
            str(config),
        ]
    )

    assert exit_code == 2
    payload = _stdout_json(capsys)
    assert payload["status"] == "failed"
    assert payload["config_error"]["path"] == str(config)
    assert "YAML object" in payload["config_error"]["message"]


def test_run_malformed_runtime_config_exits_structured_config_error(tmp_path: Path, capsys) -> None:
    root = _automation_root(tmp_path)
    config = tmp_path / "runtime.yaml"
    _write(config, "environment: [unterminated\n")

    exit_code = main(
        [
            "run",
            "--automation-root",
            str(root),
            "--scenario",
            str(root / "scenarios" / "login.yaml"),
            "--environment",
            "local",
            "--runtime-config",
            str(config),
        ]
    )

    assert exit_code == 2
    payload = _stdout_json(capsys)
    assert payload["status"] == "failed"
    assert payload["config_error"]["path"] == str(config)
    assert payload["config_error"]["message"] == "invalid runtime config YAML"


def test_run_invalid_utf8_runtime_config_exits_structured_config_error(tmp_path: Path, capsys) -> None:
    root = _automation_root(tmp_path)
    config = tmp_path / "runtime.yaml"
    config.write_bytes(b"\xff\xfe\xfa")

    exit_code = main(
        [
            "run",
            "--automation-root",
            str(root),
            "--scenario",
            str(root / "scenarios" / "login.yaml"),
            "--environment",
            "local",
            "--runtime-config",
            str(config),
        ]
    )

    assert exit_code == 2
    payload = _stdout_json(capsys)
    assert payload["status"] == "failed"
    assert payload["command"] == "run"
    assert payload["config_error"]["path"] == str(config)
    assert payload["config_error"]["message"] == "invalid runtime config encoding"


def test_run_malformed_runtime_config_does_not_echo_secret_value(tmp_path: Path, capsys) -> None:
    root = _automation_root(tmp_path)
    config = tmp_path / "runtime.yaml"
    secret = "Bearer abcdefghijklmnopqrstuvwxyz1234567890"
    _write(config, f"token: {secret}\nenvironment: [unterminated\n")

    exit_code = main(
        [
            "run",
            "--automation-root",
            str(root),
            "--scenario",
            str(root / "scenarios" / "login.yaml"),
            "--environment",
            "local",
            "--runtime-config",
            str(config),
        ]
    )

    assert exit_code == 2
    stdout = capsys.readouterr().out
    payload = json.loads(stdout)
    assert payload["config_error"]["message"] == "invalid runtime config YAML"
    assert secret not in stdout
    assert "token:" not in stdout
    assert "environment: [unterminated" not in stdout


def test_run_compile_error_exits_result_failure(tmp_path: Path, capsys) -> None:
    root = _automation_root(tmp_path)
    _write(
        root / "scenarios" / "login.yaml",
        _scenario_yaml(
            steps="""
- stepId: missing-target
  action: click
  target: missing-target
""",
        ),
    )

    exit_code = main(
        [
            "run",
            "--automation-root",
            str(root),
            "--scenario",
            str(root / "scenarios" / "login.yaml"),
            "--environment",
            "local",
        ]
    )

    assert exit_code == 1
    payload = _stdout_json(capsys)
    assert payload["status"] == "failed"
    assert payload["executionStatus"] == "failed"
    assert payload["automationHealth"] == "blocked"
    assert payload["ciVerdict"] == "fail"
    assert payload["diagnostics"]["errors"]


def test_run_uia_fail_exits_failed(tmp_path: Path, capsys) -> None:
    root = _automation_root(tmp_path)

    exit_code = main(
        [
            "run",
            "--automation-root",
            str(root),
            "--scenario",
            str(root / "scenarios" / "login.yaml"),
            "--environment",
            "local",
            "--fixture",
            json.dumps({"steps": {"press": {"uia": "fail"}}}),
        ]
    )

    assert exit_code == 1
    payload = _stdout_json(capsys)
    assert payload["status"] == "failed"
    assert payload["executionStatus"] == "failed"
    assert payload["automationHealth"] == "failed"
    assert payload["ciVerdict"] == "fail"
    assert payload["steps"][1]["status"] == "failed"


def test_run_interactive_coverage_gap_with_vision_fact_still_requires_uia(tmp_path: Path, capsys) -> None:
    root = _automation_root(tmp_path)

    exit_code = main(
        [
            "run",
            "--automation-root",
            str(root),
            "--scenario",
            str(root / "scenarios" / "login.yaml"),
            "--environment",
            "local",
            "--fixture",
            json.dumps({"steps": {"press": {"uia": "coverage-gap", "vision": "pass"}}}),
        ]
    )

    assert exit_code == 1
    payload = _stdout_json(capsys)
    assert payload["status"] == "failed-uia-action-required"
    assert payload["executionStatus"] == "failed"
    assert payload["automationHealth"] == "blocked"
    assert payload["ciVerdict"] == "fail"
    assert payload["coverageGaps"][0]["stepId"] == "press"
    assert payload["fallbacks"] == []


def test_run_interactive_coverage_gap_with_pointer_fact_succeeds_with_reviewed_fallback(
    tmp_path: Path,
    capsys,
) -> None:
    root = _automation_root(tmp_path)
    _add_reviewed_pointer_submit_locator(root)
    _write(
        root / "flows.yaml",
        _flows_yaml(
            steps="""
- stepId: press
  action: click
  target: submit-button
  fallbackVia: pointer
"""
        ),
    )

    exit_code = main(
        [
            "run",
            "--automation-root",
            str(root),
            "--scenario",
            str(root / "scenarios" / "login.yaml"),
            "--environment",
            "local",
            "--fixture",
            json.dumps(
                {
                    "steps": {
                        "press": {
                            "uia": "interactive-gap",
                            "pointer": {
                                "status": "pass",
                                "uniqueMatch": True,
                                "confidence": 0.95,
                                "preActionRecapture": "pass",
                                "postcondition": "pass",
                            },
                        }
                    }
                }
            ),
        ]
    )

    assert exit_code == 0
    payload = _stdout_json(capsys)
    assert payload["status"] == "passed-with-pointer-fallback"
    assert payload["executionStatus"] == "passed"
    assert payload["automationHealth"] == "known-fallback"
    assert payload["ciVerdict"] == "pass"
    assert payload["steps"][1]["status"] == "passed-with-pointer-fallback"
    assert payload["steps"][1]["pointerStatus"] == "pass"
    assert payload["fallbacks"] == [
        {
            "scenarioId": "login",
            "stepId": "press",
            "action": "click",
            "from": "uia",
            "to": "pointer",
            "uiaStatus": "interactive-gap",
            "pointerStatus": "pass",
            "reason": "uia-action-required",
        }
    ]
    assert payload["coverageGaps"][0]["reason"] == "uia-action-required"


def test_run_pointer_fallback_fails_closed_when_match_is_not_unique(tmp_path: Path, capsys) -> None:
    root = _automation_root(tmp_path)
    _add_reviewed_pointer_submit_locator(root)
    _write(
        root / "flows.yaml",
        _flows_yaml(
            steps="""
- stepId: press
  action: click
  target: submit-button
  fallbackVia: pointer
"""
        ),
    )

    exit_code = main(
        [
            "run",
            "--automation-root",
            str(root),
            "--scenario",
            str(root / "scenarios" / "login.yaml"),
            "--environment",
            "local",
            "--fixture",
            json.dumps(
                {
                    "steps": {
                        "press": {
                            "uia": "interactive-gap",
                            "pointer": {
                                "status": "pass",
                                "uniqueMatch": False,
                                "confidence": 0.95,
                                "preActionRecapture": "pass",
                                "postcondition": "pass",
                            },
                        }
                    }
                }
            ),
        ]
    )

    assert exit_code == 1
    payload = _stdout_json(capsys)
    assert payload["status"] == "failed-pointer-fallback"
    assert payload["steps"][1]["status"] == "failed-pointer-fallback"
    assert payload["steps"][1]["pointerStatus"] == "fail"
    assert payload["steps"][1]["pointerFailureReason"] == "match-not-unique"


def test_run_visual_coverage_gap_with_vision_pass_succeeds_with_fallback(tmp_path: Path, capsys) -> None:
    root = _automation_root(tmp_path)
    _add_reviewed_vision_submit_locator(root)
    _write(
        root / "scenarios" / "login.yaml",
        _scenario_yaml(
            steps="""
- stepId: visual-proof
  action: wait_visible
  target: submit-button
  fallbackVia: vision
""",
        ),
    )

    exit_code = main(
        [
            "run",
            "--automation-root",
            str(root),
            "--scenario",
            str(root / "scenarios" / "login.yaml"),
            "--environment",
            "local",
            "--fixture",
            json.dumps({"steps": {"visual-proof": {"uia": "coverage-gap", "vision": "pass"}}}),
        ]
    )

    assert exit_code == 0
    payload = _stdout_json(capsys)
    assert payload["status"] == "passed-with-visual-fallback"
    assert payload["executionStatus"] == "passed"
    assert payload["automationHealth"] == "known-fallback"
    assert payload["ciVerdict"] == "pass"
    assert payload["steps"][0]["status"] == "passed-with-visual-fallback"
    assert payload["fallbacks"][0]["stepId"] == "visual-proof"
    assert payload["coverageGaps"][0]["stepId"] == "visual-proof"


def test_run_visual_coverage_gap_missing_vision_fails_coverage(tmp_path: Path, capsys) -> None:
    root = _automation_root(tmp_path)
    _add_reviewed_vision_submit_locator(root)
    _write(
        root / "scenarios" / "login.yaml",
        _scenario_yaml(
            steps="""
- stepId: visual-proof
  action: wait_visible
  target: submit-button
  fallbackVia: vision
""",
        ),
    )

    exit_code = main(
        [
            "run",
            "--automation-root",
            str(root),
            "--scenario",
            str(root / "scenarios" / "login.yaml"),
            "--environment",
            "local",
            "--fixture",
            json.dumps({"steps": {"visual-proof": {"uia": "coverage-gap"}}}),
        ]
    )

    assert exit_code == 1
    payload = _stdout_json(capsys)
    assert payload["status"] == "failed-coverage"
    assert payload["executionStatus"] == "failed"
    assert payload["automationHealth"] == "blocked"
    assert payload["ciVerdict"] == "fail"
    assert payload["fallbacks"] == []
    assert payload["coverageGaps"][0]["stepId"] == "visual-proof"


def test_run_visual_coverage_gap_failing_vision_fallback_fails_coverage(tmp_path: Path, capsys) -> None:
    root = _automation_root(tmp_path)
    _add_reviewed_vision_submit_locator(root)
    _write(
        root / "scenarios" / "login.yaml",
        _scenario_yaml(
            steps="""
- stepId: visual-proof
  action: wait_visible
  target: submit-button
  fallbackVia: vision
""",
        ),
    )

    exit_code = main(
        [
            "run",
            "--automation-root",
            str(root),
            "--scenario",
            str(root / "scenarios" / "login.yaml"),
            "--environment",
            "local",
            "--fixture",
            json.dumps({"steps": {"visual-proof": {"uia": "coverage-gap", "vision": "fail"}}}),
        ]
    )

    assert exit_code == 1
    payload = _stdout_json(capsys)
    assert payload["status"] == "failed-coverage"
    assert payload["steps"][0]["visionStatus"] == "fail"
    assert payload["fallbacks"] == []


def test_run_invalid_fixture_json_exits_structured_config_error(tmp_path: Path, capsys) -> None:
    root = _automation_root(tmp_path)

    exit_code = main(
        [
            "run",
            "--automation-root",
            str(root),
            "--scenario",
            str(root / "scenarios" / "login.yaml"),
            "--environment",
            "local",
            "--fixture",
            "{invalid",
        ]
    )

    assert exit_code == 2
    payload = _stdout_json(capsys)
    assert payload["status"] == "failed"
    assert payload["command"] == "run"
    assert payload["config_error"]["path"] == "fixture"


def test_run_invalid_fixture_json_wins_over_non_live_compile_errors(tmp_path: Path, capsys) -> None:
    root = _automation_root(tmp_path)
    (root / "flows.yaml").unlink()

    exit_code = main(
        [
            "run",
            "--automation-root",
            str(root),
            "--scenario",
            str(root / "scenarios" / "login.yaml"),
            "--environment",
            "local",
            "--fixture",
            "{invalid",
        ]
    )

    assert exit_code == 2
    payload = _stdout_json(capsys)
    assert payload["status"] == "failed"
    assert payload["command"] == "run"
    assert payload["config_error"]["path"] == "fixture"


def test_direct_script_run_emits_result(tmp_path: Path) -> None:
    root = _automation_root(tmp_path)
    script_path = SKILL_ROOT / "scripts" / "client_automation_testing.py"

    result = subprocess.run(
        [
            sys.executable,
            str(script_path),
            "run",
            "--automation-root",
            str(root),
            "--scenario",
            str(root / "scenarios" / "login.yaml"),
            "--environment",
            "local",
        ],
        cwd=SKILL_ROOT,
        capture_output=True,
        check=False,
        text=True,
    )

    assert result.returncode == 0
    payload = json.loads(result.stdout)
    assert payload["command"] == "run"
    assert payload["status"] == "passed"


def test_module_run_emits_result(tmp_path: Path) -> None:
    root = _automation_root(tmp_path)

    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "scripts.client_automation_testing",
            "run",
            "--automation-root",
            str(root),
            "--scenario",
            str(root / "scenarios" / "login.yaml"),
            "--environment",
            "local",
        ],
        cwd=SKILL_ROOT,
        capture_output=True,
        check=False,
        text=True,
    )

    assert result.returncode == 0
    payload = json.loads(result.stdout)
    assert payload["command"] == "run"
    assert payload["status"] == "passed"


def test_scan_secrets_allows_secret_ref(tmp_path: Path, capsys) -> None:
    root = _automation_root(tmp_path)
    _write(root / "variants.yaml", "credentials:\n  password:\n    secretRef: LOGIN_PASSWORD\n")

    exit_code = main(["scan-secrets", "--automation-root", str(root), "--all"])

    assert exit_code == 0
    payload = _stdout_json(capsys)
    assert payload["status"] == "passed"
    assert payload["finding_count"] == 0
    assert payload["findings"] == []


def test_scan_secrets_fails_for_inline_password_and_token(tmp_path: Path, capsys) -> None:
    root = _automation_root(tmp_path)
    _write(
        root / "variants.yaml",
        """
credentials:
  password: correct-horse-battery-staple
headers:
  token: Bearer abcdefghijklmnopqrstuvwxyz1234567890
""",
    )

    exit_code = main(["scan-secrets", "--automation-root", str(root), "--all"])

    assert exit_code == 1
    payload = _stdout_json(capsys)
    assert payload["status"] == "failed"
    assert payload["finding_count"] >= 2
    assert {finding["key"] for finding in payload["findings"]} >= {"credentials.password", "headers.token"}


def test_scan_secrets_missing_root_exits_config_error(tmp_path: Path, capsys) -> None:
    missing_root = tmp_path / "missing"

    exit_code = main(["scan-secrets", "--automation-root", str(missing_root), "--all"])

    assert exit_code == 2
    payload = _stdout_json(capsys)
    assert payload["status"] == "failed"
    assert payload["command"] == "scan-secrets"
    assert payload["finding_count"] == 0
    assert payload["findings"] == []
    assert payload["config_error"]


def test_direct_script_scan_secrets_missing_root_exits_config_error(tmp_path: Path) -> None:
    missing_root = tmp_path / "missing"
    script_path = SKILL_ROOT / "scripts" / "client_automation_testing.py"

    result = subprocess.run(
        [
            sys.executable,
            str(script_path),
            "scan-secrets",
            "--automation-root",
            str(missing_root),
            "--all",
        ],
        cwd=SKILL_ROOT,
        capture_output=True,
        check=False,
        text=True,
    )

    assert result.returncode == 2
    payload = json.loads(result.stdout)
    assert payload["status"] == "failed"
    assert payload["command"] == "scan-secrets"
    assert payload["finding_count"] == 0
    assert payload["findings"] == []
    assert payload["config_error"]


def test_module_scan_secrets_missing_root_exits_config_error(tmp_path: Path) -> None:
    missing_root = tmp_path / "missing"

    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "scripts.client_automation_testing",
            "scan-secrets",
            "--automation-root",
            str(missing_root),
            "--all",
        ],
        cwd=SKILL_ROOT,
        capture_output=True,
        check=False,
        text=True,
    )

    assert result.returncode == 2
    payload = json.loads(result.stdout)
    assert payload["status"] == "failed"
    assert payload["command"] == "scan-secrets"
    assert payload["finding_count"] == 0
    assert payload["findings"] == []
    assert payload["config_error"]


def _stdout_json(capsys) -> dict[str, object]:
    return json.loads(capsys.readouterr().out)


def _automation_root(tmp_path: Path) -> Path:
    root = tmp_path / "automation"
    (root / "scenarios").mkdir(parents=True)
    _write(root / "locators.yaml", _locators_yaml())
    _write(root / "flows.yaml", _flows_yaml())
    _write(root / "scenarios" / "login.yaml", _scenario_yaml())
    return root


def _write(path: Path, text: str) -> None:
    path.write_text(text.lstrip(), encoding="utf-8")


def _write_json(path: Path, payload: dict[str, object]) -> None:
    path.write_text(json.dumps(payload, sort_keys=True, indent=2), encoding="utf-8")


def _fresh_coverage_snapshot(root: Path, tmp_path: Path, capsys) -> Path:
    snapshot = tmp_path / "coverage-snapshot.json"
    compiled_ir = tmp_path / "compiled-ir.json"
    exit_code = main(["compile", "--automation-root", str(root), "--all", "--output", str(compiled_ir)])
    assert exit_code == 0
    assert capsys.readouterr().out == ""
    compiled_payload = json.loads(compiled_ir.read_text(encoding="utf-8"))
    snapshot_source_hashes = compiled_payload.get("sourceHashes")
    snapshot_variant_profile = compiled_payload.get("variantProfile")
    if snapshot_source_hashes is None:
        snapshot_source_hashes = compiled_payload["scenarios"][0]["sourceHashes"]
        snapshot_variant_profile = compiled_payload["scenarios"][0]["variantProfile"]
    _write_json(
        snapshot,
        {
            "sourceHashes": snapshot_source_hashes,
            "variantProfile": snapshot_variant_profile,
        },
    )
    return snapshot


def _fresh_multi_scenario_coverage_snapshot(root: Path, tmp_path: Path, capsys) -> Path:
    snapshot = tmp_path / "coverage-snapshot.json"
    compiled_ir = tmp_path / "compiled-ir.json"
    exit_code = main(["compile", "--automation-root", str(root), "--all", "--output", str(compiled_ir)])
    assert exit_code == 0
    assert capsys.readouterr().out == ""
    compiled_payload = json.loads(compiled_ir.read_text(encoding="utf-8"))
    compiled_scenarios = compiled_payload["scenarios"]
    _write_json(
        snapshot,
        {
            "sourceHashes": compiled_scenarios[0]["sourceHashes"],
            "scenarios": [
                {
                    "scenarioId": scenario["scenarioId"],
                    "variantProfile": scenario["variantProfile"],
                }
                for scenario in compiled_scenarios
            ],
        },
    )
    return snapshot


def _locators_yaml() -> str:
    return """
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
"""


def _flows_yaml(
    *,
    steps: str = """
- stepId: press
  action: click
  target: submit-button
  fallbackVia: null
""",
) -> str:
    return f"""
apiVersion: client-automation-contracts.v1
kind: FlowSet
metadata:
  id: flows
flows:
  submit:
    reviewState: reviewed
    steps:
{_indent(steps, 6)}
"""


def _scenario_yaml(
    *,
    scenario_id: str = "login",
    variant_profile: str = "compact",
    business_domain: str | None = None,
    steps: str = """
- stepId: start
  action: wait
  fallbackVia: null
- stepId: submit-flow
  action: run_flow
  flow: submit
""",
) -> str:
    business_domain_line = f"\n  businessDomain: {business_domain}" if business_domain is not None else ""
    return f"""
apiVersion: client-automation-contracts.v1
kind: Scenario
metadata:
  id: {scenario_id}{business_domain_line}
defaults:
  variantProfile: {variant_profile}
  via: uia
steps:
{_indent(steps, 2)}
assertions: []
policy: {{}}
"""


def _indent(text: str, spaces: int) -> str:
    prefix = " " * spaces
    return "\n".join(f"{prefix}{line}" if line else line for line in text.strip().splitlines())


def _add_reviewed_vision_submit_locator(root: Path) -> None:
    _write(
        root / "locators.yaml",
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
""",
    )


def _add_reviewed_pointer_submit_locator(root: Path) -> None:
    _write(
        root / "locators.yaml",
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
        region: footer.actions
      reviewState: reviewed
    pointer:
      target: submit-button
      selectors:
        point: center
      reviewState: reviewed
""",
    )


