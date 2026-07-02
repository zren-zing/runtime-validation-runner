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
from scripts.evidence import build_result_document, normalize_artifact_path, normalize_platform


def test_build_result_document_contains_required_fields() -> None:
    doc = build_result_document(
        run_id="run-001",
        scenario_id="RVA-LOGIN-001",
        platform="windows",
        status="passed",
        started_at="2026-04-16T00:00:00Z",
        finished_at="2026-04-16T00:00:10Z",
        steps=[],
        artifacts=[],
        error=None,
        assertions=[{"type": "control_visible", "status": "passed"}],
        diagnostics={"status": "not-configured"},
        input_profile={"secrets_inlined": False},
    )

    assert doc["run_id"] == "run-001"
    assert doc["scenario_id"] == "RVA-LOGIN-001"
    assert doc["platform"] == "windows"
    assert doc["status"] == "passed"
    assert doc["started_at"] == "2026-04-16T00:00:00Z"
    assert doc["finished_at"] == "2026-04-16T00:00:10Z"
    assert doc["steps"] == []
    assert doc["artifacts"] == []
    assert doc["error"] is None
    assert doc["assertions"] == [{"type": "control_visible", "status": "passed"}]
    assert doc["diagnostics"] == {"status": "not-configured"}
    assert doc["input_profile"] == {"secrets_inlined": False}


@pytest.mark.parametrize(
    ("raw_name", "expected"),
    [
        ("Windows", "windows"),
        ("Linux", "linux"),
        ("Darwin", "macos"),
    ],
)
def test_normalize_platform_maps_known_system_names(raw_name: str, expected: str) -> None:
    assert normalize_platform(raw_name) == expected


def test_normalize_artifact_path_returns_run_relative_posix_path(tmp_path: Path) -> None:
    run_dir = tmp_path / "run-001"
    artifact_path = run_dir / "screenshots" / "01-login-page.png"
    artifact_path.parent.mkdir(parents=True)
    artifact_path.write_bytes(b"fake-image")

    normalized = normalize_artifact_path(run_dir=run_dir, artifact_path=artifact_path)

    assert normalized == "screenshots/01-login-page.png"


def test_normalize_artifact_path_rejects_paths_outside_run_dir(tmp_path: Path) -> None:
    run_dir = tmp_path / "run-001"
    outside_path = tmp_path / "escape.png"
    outside_path.write_bytes(b"fake-image")

    with pytest.raises(ValueError, match="artifact path escapes run_dir"):
        normalize_artifact_path(run_dir=run_dir, artifact_path=outside_path)


