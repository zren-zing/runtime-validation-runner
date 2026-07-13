from __future__ import annotations

import json
from pathlib import Path

import pytest

from rvr_v3.cli import COMMANDS, main


def test_config_init_materializes_runtime_files(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    root = tmp_path / "runtime-validation"

    assert "config" in COMMANDS
    status = main(
        [
            "config",
            "--automation-root",
            str(root),
            "--init",
            "--json",
        ]
    )

    assert status == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is True
    assert payload["command"] == "config"
    assert payload["ready"] is False
    assert (root / "config/runtime.yaml").is_file()
    assert (root / ".env").is_file()
    assert (root / "config/runtime.example.yaml").is_file()
    assert (root / "config/runtime.env.example").is_file()
    ignore_text = (root / ".gitignore").read_text(encoding="utf-8")
    assert ".env" in ignore_text.splitlines()
    assert "config/runtime.yaml" in ignore_text.splitlines()
    assert set(payload["created"]) == {
        ".env",
        ".gitignore",
        "config/runtime.env.example",
        "config/runtime.example.yaml",
        "config/runtime.yaml",
    }


def test_config_init_is_idempotent_and_does_not_overwrite_files(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    root = tmp_path / "runtime-validation"
    args = ["config", "--automation-root", str(root), "--init", "--json"]
    assert main(args) == 0
    capsys.readouterr()
    tracked_files = (
        root / "config/runtime.yaml",
        root / ".env",
        root / "config/runtime.example.yaml",
        root / "config/runtime.env.example",
    )
    for path in tracked_files:
        path.write_text(path.read_text(encoding="utf-8") + "# consumer edit\n", encoding="utf-8")
    expected = {path: path.read_bytes() for path in tracked_files}

    assert main(args) == 0

    payload = json.loads(capsys.readouterr().out)
    assert payload["created"] == []
    assert set(payload["existing"]) == {
        ".env",
        ".gitignore",
        "config/runtime.env.example",
        "config/runtime.example.yaml",
        "config/runtime.yaml",
    }
    assert {path: path.read_bytes() for path in tracked_files} == expected
    ignore_lines = (root / ".gitignore").read_text(encoding="utf-8").splitlines()
    assert ignore_lines.count(".env") == 1
    assert ignore_lines.count("config/runtime.yaml") == 1


def test_config_status_reports_missing_keys_without_values(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root = tmp_path / "runtime-validation"
    assert main(["config", "--automation-root", str(root), "--init", "--json"]) == 0
    capsys.readouterr()
    for env_name in (
        "RVR_V3_BRIDGE_TOKEN",
        "RVR_V3_USERNAME",
        "RVR_V3_PASSWORD",
        "RVR_V3_CLIENT_LOG_ROOT",
        "RVR_V3_APP_LOG_PATH",
        "RVR_V3_APP_LOG_GLOB",
    ):
        monkeypatch.delenv(env_name, raising=False)

    status = main(["config", "--automation-root", str(root), "--json"])

    assert status == 1
    output = capsys.readouterr().out
    payload = json.loads(output)
    assert payload["ok"] is False
    assert payload["ready"] is False
    assert payload["missing"]["runtimeConfig"] == [
        "bridge.bridgeSessionId",
        "bridge.windowBinding",
    ]
    assert payload["missing"]["env"] == [
        "RVR_V3_BRIDGE_TOKEN",
        "RVR_V3_CLIENT_LOG_ROOT",
        "RVR_V3_PASSWORD",
        "RVR_V3_USERNAME",
    ]
    assert "<bridge-token>" not in output
    assert "<test-password>" not in output


def test_config_status_uses_process_environment_without_echoing_values(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root = tmp_path / "runtime-validation"
    assert main(["config", "--automation-root", str(root), "--init", "--json"]) == 0
    capsys.readouterr()
    runtime_path = root / "config/runtime.yaml"
    runtime_path.write_text(
        runtime_path.read_text(encoding="utf-8")
        .replace("<bridge-session-id>", "session-live")
        .replace("<window-binding>", "window-live"),
        encoding="utf-8",
    )
    env_values = {
        "RVR_V3_BRIDGE_TOKEN": "env-file-token-marker",
        "RVR_V3_USERNAME": "env-file-username-marker",
        "RVR_V3_PASSWORD": "env-file-password-marker",
        "RVR_V3_CLIENT_LOG_ROOT": "client-log-root-marker",
        "RVR_V3_APP_LOG_PATH": "app.log",
        "RVR_V3_APP_LOG_GLOB": "app-*.log",
    }
    (root / ".env").write_text(
        "\n".join(f"{key}={value}" for key, value in env_values.items()) + "\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("RVR_V3_BRIDGE_TOKEN", "process-token-marker")

    status = main(["config", "--automation-root", str(root), "--json"])

    assert status == 0
    output = capsys.readouterr().out
    payload = json.loads(output)
    assert payload["ready"] is True
    assert payload["missing"] == {"runtimeConfig": [], "env": []}
    for secret_value in (*env_values.values(), "process-token-marker"):
        assert secret_value not in output
