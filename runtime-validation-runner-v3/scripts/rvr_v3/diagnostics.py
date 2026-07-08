from __future__ import annotations

import json
import re
from copy import deepcopy
from pathlib import Path
from typing import Any

from rvr_v3.loader import LoadError
from rvr_v3.subagent_contracts import ContractError, validate_subagent_output
from rvr_v3.trace import REDACTED_SECRET_MARKER


API_VERSION = "runtime-validation-runner-v3/v1"


class DiagnosisError(ValueError):
    def __init__(self, message: str, *, status: int = 2):
        super().__init__(message)
        self.status = status


def write_diagnosis(
    *,
    automation_root: str | Path,
    failure_context: dict[str, object],
    subagent_report: dict[str, object],
    output_dir: str | Path,
) -> dict[str, object]:
    validate_subagent_output("failure-diagnoser", subagent_report)
    if subagent_report.get("recommendedCommand") == "act":
        raise ContractError("failure-diagnoser recommendedCommand must not be act")

    context = _validate_failure_context(failure_context)
    destination = _resolve_path_under_root(automation_root, output_dir)
    failed_command = str(context["failedCommand"])
    evidence_paths = list(context.get("evidencePaths", []))
    report = _sanitize(deepcopy(subagent_report))
    safe_to_rerun = bool(context.get("safeToRerun", report.get("safeToRerun")))

    payload: dict[str, object] = {
        "apiVersion": API_VERSION,
        "kind": "FailureDiagnosis",
        "status": str(report["status"]),
        "failedCommand": failed_command,
        "error": _sanitize(str(context["error"])),
        "evidencePaths": evidence_paths,
        "safeToRerun": safe_to_rerun,
        "diagnosis": report,
    }
    if "recommendedCommand" in report:
        payload["recommendedCommand"] = report["recommendedCommand"]

    destination.mkdir(parents=True, exist_ok=True)
    artifact_path = destination / "failure-diagnosis.json"
    _atomic_write_json(artifact_path, payload)

    result: dict[str, object] = {
        "diagnosisPath": str(artifact_path),
        "status": str(report["status"]),
        "safeToRerun": safe_to_rerun,
    }
    if "recommendedCommand" in report:
        result["recommendedCommand"] = report["recommendedCommand"]
    return result


def _validate_failure_context(value: object) -> dict[str, object]:
    if not isinstance(value, dict):
        raise DiagnosisError("failure_context must be a JSON object")
    failed_command = value.get("failedCommand")
    if not isinstance(failed_command, str) or not failed_command:
        raise DiagnosisError("failedCommand must be a non-empty string")
    error = value.get("error")
    if not isinstance(error, str) or not error:
        raise DiagnosisError("error must be a non-empty string")
    evidence_paths = value.get("evidencePaths", [])
    if not isinstance(evidence_paths, list) or not all(isinstance(path, str) for path in evidence_paths):
        raise DiagnosisError("evidencePaths must be a list of strings")
    safe_to_rerun = value.get("safeToRerun")
    if "safeToRerun" in value and not isinstance(safe_to_rerun, bool):
        raise DiagnosisError("safeToRerun must be a boolean")
    return value


def _resolve_path_under_root(automation_root: str | Path, path: str | Path) -> Path:
    root = Path(automation_root).resolve()
    requested = Path(path)
    target = requested.resolve() if requested.is_absolute() else (root / requested).resolve()
    if not target.is_relative_to(root):
        raise LoadError(f"Path escapes automation root: {requested.as_posix()}")
    return target


def _atomic_write_json(path: Path, payload: dict[str, object]) -> None:
    temp = path.with_name(f".{path.name}.tmp")
    temp.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    temp.replace(path)


def _sanitize(value: Any, *, field_name: str = "") -> Any:
    if isinstance(value, dict):
        return {str(key): _sanitize(item, field_name=str(key)) for key, item in value.items()}
    if isinstance(value, list):
        return [_sanitize(item, field_name=field_name) for item in value]
    if _is_sensitive_field(field_name):
        return REDACTED_SECRET_MARKER
    if isinstance(value, str):
        return _redact_free_text(value)
    return value


def _is_sensitive_field(field_name: str) -> bool:
    normalized = field_name.replace("-", "_").lower()
    return any(part in normalized for part in ("password", "secret", "token", "key", "api_key", "apikey"))


def _redact_free_text(value: str) -> str:
    return re.sub(
        r"(?i)\b(password|token|secret|api[_ -]?key|apikey|key)(\s*[:=]\s*|\s+)\S+",
        lambda match: f"{match.group(1)}{match.group(2)}{REDACTED_SECRET_MARKER}",
        value,
    )
