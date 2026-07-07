from __future__ import annotations

import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "scripts" / "rvr_v3.py"
COMMANDS = (
    "validate",
    "observe",
    "act",
    "explore",
    "run",
    "export",
    "review",
    "release-gate",
)


def run_cli(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(CLI), *args],
        cwd=ROOT,
        text=True,
        capture_output=True,
        check=False,
    )


def test_console_help_lists_all_commands() -> None:
    result = run_cli("--help")

    assert result.returncode == 0
    for command in COMMANDS:
        assert command in result.stdout


def test_module_entrypoint_lists_all_commands() -> None:
    result = subprocess.run(
        [sys.executable, "-m", "rvr_v3", "--help"],
        cwd=ROOT,
        text=True,
        capture_output=True,
        check=False,
    )

    assert result.returncode == 0
    for command in COMMANDS:
        assert command in result.stdout


def test_unknown_command_exits_nonzero() -> None:
    result = run_cli("unknown-command")

    assert result.returncode != 0
    assert "unknown-command" in result.stderr


def test_missing_command_exits_nonzero() -> None:
    result = run_cli()

    assert result.returncode != 0
    assert "usage:" in result.stderr


def test_isolated_install_entrypoints_list_all_commands(tmp_path: Path) -> None:
    venv = tmp_path / "venv"
    subprocess.run(
        [sys.executable, "-m", "venv", str(venv)],
        cwd=ROOT,
        check=True,
    )
    python = venv / "Scripts" / "python.exe"
    console = venv / "Scripts" / "rvr-v3.exe"

    subprocess.run(
        [str(python), "-m", "pip", "install", "--no-deps", "-e", str(ROOT)],
        cwd=ROOT,
        check=True,
    )

    for command in ([str(console), "--help"], [str(python), "-m", "rvr_v3", "--help"]):
        result = subprocess.run(
            command,
            cwd=tmp_path,
            text=True,
            capture_output=True,
            check=False,
        )
        assert result.returncode == 0, result.stderr
        for cli_command in COMMANDS:
            assert cli_command in result.stdout
