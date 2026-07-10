from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from rvr_v3.cli import COMMANDS

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "scripts" / "rvr_v3.py"


def run_cli(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(CLI), *args],
        cwd=ROOT,
        text=True,
        capture_output=True,
        check=False,
    )


def test_script_help_lists_all_commands() -> None:
    result = run_cli("--help")

    assert result.returncode == 0
    for command in COMMANDS:
        assert command in result.stdout


def test_script_entrypoint_works_from_external_cwd(tmp_path: Path) -> None:
    result = subprocess.run(
        [sys.executable, str(CLI), "--help"],
        cwd=tmp_path,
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
