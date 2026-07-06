from __future__ import annotations

import json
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
from scripts.models import ScenarioDefinition, ScenarioStep
import scripts.run as run_module

main = run_module.main


def test_normalize_step_paths_resolves_launch_app_exe_from_scenario_ancestor(tmp_path: Path) -> None:
    repo_root = tmp_path / "repo"
    scenario_dir = repo_root / "scripts" / "rva" / "scenarios"
    exe_path = repo_root / "build" / "bin" / "ClientApp.exe"
    scenario_dir.mkdir(parents=True)
    exe_path.parent.mkdir(parents=True)
    exe_path.write_bytes(b"exe")
    scenario_path = scenario_dir / "RVA-LOGIN-001.yaml"
    scenario_path.write_text("id: RVA-LOGIN-001\n", encoding="utf-8")

    scenario = ScenarioDefinition(
        scenario_id="RVA-LOGIN-001",
        name="login",
        timeout_s=45,
        steps=[
            ScenarioStep(action="launch_app", params={"exe": "build/bin/ClientApp.exe"}),
        ],
    )

    normalized = run_module._normalize_step_paths(scenario, scenario_path=scenario_path)

    assert normalized.steps[0].params["exe"] == str(exe_path.resolve())


def test_build_run_dir_uses_project_root_from_scenario_path(tmp_path: Path) -> None:
    repo_root = tmp_path / "repo"
    scenario_dir = repo_root / "scripts" / "rva" / "scenarios"
    scenario_dir.mkdir(parents=True)
    (repo_root / "build").mkdir()
    scenario_path = scenario_dir / "RVA-LOGIN-001.yaml"
    scenario_path.write_text("id: RVA-LOGIN-001\n", encoding="utf-8")

    run_dir = run_module._build_run_dir("RVA-LOGIN-001", scenario_path=scenario_path)

    assert run_dir.parent == repo_root / "build" / "runtime-validation"


def test_collect_runtime_diagnostics_reads_configured_logs(tmp_path: Path) -> None:
    project_root = tmp_path / "repo"
    log_path = project_root / "logs" / "ClientApp.log"
    log_path.parent.mkdir(parents=True)
    log_path.write_text(
        "\n".join(
            [
                "[INFO] startup ok",
                "[ERROR] /api/login request failed, http status 500",
                "[WARNING] retry login request",
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    diagnostics = run_module._collect_runtime_diagnostics(
        runtime_config={"log_files": ["logs/ClientApp.log"], "log_tail_lines": 50},
        project_root=project_root,
        config_path=None,
    )

    assert diagnostics["status"] == "configured"
    assert diagnostics["error_count"] == 1
    assert diagnostics["warning_count"] == 1
    assert diagnostics["interface_error_count"] == 1
    assert diagnostics["interface_errors"][0]["line"] == 2
    assert diagnostics["log_sources"] == [str(log_path.resolve())]


def test_collect_runtime_diagnostics_reports_missing_log_sources(tmp_path: Path) -> None:
    project_root = tmp_path / "repo"
    project_root.mkdir(parents=True)

    diagnostics = run_module._collect_runtime_diagnostics(
        runtime_config={"log_files": ["logs/missing.log"]},
        project_root=project_root,
        config_path=None,
    )

    assert diagnostics["status"] == "not-configured"
    assert diagnostics["missing_log_sources"] == [str((project_root / "logs" / "missing.log").resolve())]


def test_build_stdout_summary_includes_debug_warning_count() -> None:
    result = {
        "status": "passed",
        "artifacts": [],
        "error": None,
        "diagnostics": {
            "interface_errors": [],
            "debug_capture": {
                "status": "configured",
                "warning_count": 2,
            },
        },
    }

    summary = run_module._build_stdout_summary(
        scenario_id="RVA-CDB-001",
        result=result,
        result_path=Path("build/runtime-validation/result.json"),
    )

    assert summary["debug_warning_count"] == 2


def test_build_driver_passes_cdb_capture_options(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    captured: dict[str, object] = {}

    class FakeWindowsUIADriver:
        def __init__(self, **kwargs) -> None:
            captured.update(kwargs)

    monkeypatch.setattr(run_module.platform, "system", lambda: "Windows")
    monkeypatch.setattr(run_module, "WindowsUIADriver", FakeWindowsUIADriver)

    driver = run_module._build_driver(
        debug_capture="cdb",
        cdb_path="C:/debuggers/cdb.exe",
        cdb_output_dir=tmp_path / "debug-capture",
    )

    assert isinstance(driver, FakeWindowsUIADriver)
    assert captured == {
        "debug_capture": "cdb",
        "cdb_path": "C:/debuggers/cdb.exe",
        "cdb_output_dir": tmp_path / "debug-capture",
        "accessible_names": {},
    }


def test_read_accessible_names_config_accepts_mapping() -> None:
    names = run_module._read_accessible_names_config(
        {
            "accessible_names": {
                "login.username.input": "Project Username Field",
                "login.submit.button": "Sign in",
            },
        }
    )

    assert names == {
        "login.username.input": "Project Username Field",
        "login.submit.button": "Sign in",
    }


def test_read_accessible_names_config_rejects_non_mapping() -> None:
    with pytest.raises(ValueError) as exc_info:
        run_module._read_accessible_names_config({"accessible_names": ["bad"]})

    assert "accessible_names" in str(exc_info.value)


@pytest.mark.parametrize(
    ("scenario_name", "content"),
    [
        ("missing.yaml", None),
        ("invalid.yaml", "id: [broken\n"),
    ],
)
def test_main_returns_structured_json_for_missing_or_invalid_scenario(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
    scenario_name: str,
    content: str | None,
) -> None:
    scenario_path = tmp_path / scenario_name
    if content is not None:
        scenario_path.write_text(content, encoding="utf-8")

    monkeypatch.setattr(sys, "argv", ["run.py", "--scenario", str(scenario_path)])

    exit_code = main()
    payload = json.loads(capsys.readouterr().out)

    assert exit_code == 1
    assert payload["status"] == "failed"
    assert payload["artifact_count"] == 0
    assert "scenario_id" in payload
    assert "result_path" in payload
    assert Path(payload["result_path"]).is_file()
    assert "interface_error_count" in payload


