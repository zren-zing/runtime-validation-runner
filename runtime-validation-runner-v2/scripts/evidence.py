from __future__ import annotations

from copy import deepcopy
from datetime import UTC, datetime
from pathlib import Path


_PLATFORM_NAME_MAP = {
    "windows": "windows",
    "linux": "linux",
    "darwin": "macos",
}


def utc_now_iso() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def normalize_platform(raw_name: str) -> str:
    normalized = raw_name.strip().lower()
    if normalized not in _PLATFORM_NAME_MAP:
        raise ValueError(f"unsupported platform: {raw_name}")
    return _PLATFORM_NAME_MAP[normalized]


def normalize_artifact_path(*, run_dir: Path, artifact_path: Path) -> str:
    resolved_run_dir = run_dir.resolve()
    resolved_artifact_path = artifact_path.resolve()
    try:
        relative_path = resolved_artifact_path.relative_to(resolved_run_dir)
    except ValueError as exc:
        raise ValueError("artifact path escapes run_dir") from exc
    return relative_path.as_posix()


def build_result_document(
    *,
    run_id: str,
    scenario_id: str,
    platform: str,
    status: str,
    started_at: str,
    finished_at: str,
    steps: list[dict[str, object]],
    artifacts: list[dict[str, object]],
    error: dict[str, object] | None,
    assertions: list[dict[str, object]] | None = None,
    diagnostics: dict[str, object] | None = None,
    input_profile: dict[str, object] | None = None,
) -> dict[str, object]:
    return {
        "run_id": run_id,
        "scenario_id": scenario_id,
        "platform": platform,
        "status": status,
        "started_at": started_at,
        "finished_at": finished_at,
        "steps": deepcopy(steps),
        "artifacts": deepcopy(artifacts),
        "error": deepcopy(error),
        "assertions": deepcopy(assertions or []),
        "diagnostics": deepcopy(diagnostics or {}),
        "input_profile": deepcopy(input_profile or {}),
    }
