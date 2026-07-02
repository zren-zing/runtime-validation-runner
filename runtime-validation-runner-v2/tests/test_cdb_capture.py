from __future__ import annotations

from pathlib import Path
import subprocess
import sys


SKILL_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = SKILL_ROOT.parent
for module_name in list(sys.modules):
    if module_name == "scripts" or module_name.startswith("scripts."):
        del sys.modules[module_name]
for skill_name in ("client-automation-testing", "client-automation-mapper", "runtime-validation-runner-v2"):
    skill_path = str(REPO_ROOT / skill_name)
    sys.path[:] = [path for path in sys.path if path != skill_path]
sys.path.insert(0, str(SKILL_ROOT))
from scripts.cdb_capture import (
    build_cdb_attach_command,
    build_cdb_launch_command,
    build_runner_command,
    collect_warning_matches,
    find_pid_by_process_name,
)


def test_build_cdb_attach_command_uses_process_id_and_go_command() -> None:
    cdb_path = Path("C:/debuggers/cdb.exe")

    command = build_cdb_attach_command(cdb_path, 1234)

    assert command == ["C:\\debuggers\\cdb.exe", "-o", "-p", "1234", "-c", "g"]


def test_build_cdb_launch_command_enables_initial_breakpoint_bypass() -> None:
    cdb_path = Path("C:/debuggers/cdb.exe")
    exe_path = Path("E:/build/bin/ClientApp.exe")

    command = build_cdb_launch_command(cdb_path, exe_path, ["--profile", "debug"])

    assert command == [
        "C:\\debuggers\\cdb.exe",
        "-o",
        "-g",
        "-G",
        "E:\\build\\bin\\ClientApp.exe",
        "--profile",
        "debug",
    ]


def test_build_runner_command_includes_optional_config() -> None:
    command = build_runner_command(
        python_executable=Path("C:/Python/python.exe"),
        run_script=Path("E:/repo/runtime-validation-runner-v2/scripts/run.py"),
        scenario_path=Path("E:/repo/automation/scenarios/work.yaml"),
        config_path=Path("E:/repo/automation/runtime.local.yaml"),
    )

    assert command == [
        "C:\\Python\\python.exe",
        "E:\\repo\\runtime-validation-runner-v2\\scripts\\run.py",
        "--scenario",
        "E:\\repo\\automation\\scenarios\\work.yaml",
        "--config",
        "E:\\repo\\automation\\runtime.local.yaml",
    ]


def test_collect_warning_matches_filters_cdb_debug_output(tmp_path: Path) -> None:
    cdb_log = tmp_path / "cdb.log"
    cdb_log.write_text(
        "\n".join(
            [
                "startup ok",
                "qrc:/qt/qml/Components/video_window_component/VolumePopup.qml:101:21: "
                "QML QQuickRectangle: The current style does not support customization",
                "qrc:/qt/qml/Components/media_browser_component/MediaBrowserGridView.qml:218: "
                "TypeError: Cannot read property 'buildDateGroups' of null",
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    matches = collect_warning_matches(
        [cdb_log],
        ["The current style does not support customization", "TypeError"],
    )

    assert len(matches) == 2
    assert "VolumePopup.qml" in matches[0]
    assert "MediaBrowserGridView.qml" in matches[1]


def test_find_pid_by_process_name_reads_tasklist_csv(monkeypatch) -> None:
    def fake_run(*args, **kwargs):
        return subprocess.CompletedProcess(
            args=args,
            returncode=0,
            stdout='"ClientApp.exe","62460","Console","1","250,000 K"\n',
            stderr="",
        )

    monkeypatch.setattr(subprocess, "run", fake_run)

    assert find_pid_by_process_name("ClientApp") == 62460


