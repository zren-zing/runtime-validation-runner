from __future__ import annotations

import math
import re
from typing import Any


API_VERSION = "runtime-validation-runner-v3/v1"
SHA256_RE = re.compile(r"^sha256:[0-9a-f]{64}$")
EXTENSION_FIELDS = {"metadata"}
SUPPORTED_SCENARIO_ACTIONS = {
    "click",
    "doubleClick",
    "drag",
    "focus",
    "rightClick",
    "select",
    "toggle",
    "type",
    "wait",
}
VALUE_ACTIONS = {"select", "type"}
_SENSITIVE_TARGET_PARTS = ("password", "pin", "secret", "token")


class ContractError(ValueError):
    """Raised when a SubAgent output does not match the v3 contract."""


def validate_subagent_output(role: str, payload: dict[str, object]) -> None:
    """Validate one role-specific SubAgent JSON output."""

    document = _mapping(payload, "payload")
    if role == "scenario-explorer":
        _validate_scenario_explorer(document)
        return
    if role == "safety-reviewer":
        _validate_safety_reviewer(document)
        return
    if role == "failure-diagnoser":
        _validate_failure_diagnoser(document)
        return
    raise ContractError(f"Unknown SubAgent role: {role}")


def command_plan_from_subagent_output(role: str, payload: dict[str, object]) -> dict[str, object]:
    """Return the bounded next-command plan for a validated SubAgent output."""

    document = _mapping(payload, "payload")
    validate_subagent_output(role, document)
    if role == "scenario-explorer":
        return _scenario_explorer_plan(document)
    if role == "safety-reviewer":
        return _safety_reviewer_plan(document)
    if role == "failure-diagnoser":
        return _failure_diagnoser_plan(document)
    raise ContractError(f"Unknown SubAgent role: {role}")


def _validate_scenario_explorer(payload: dict[str, object]) -> None:
    status = _string(payload, "status")
    if status not in {"next-action", "observe-required", "complete", "blocked"}:
        raise ContractError(f"scenario-explorer status is invalid: {status}")
    allowed = {"status", "reason", *EXTENSION_FIELDS}
    if status == "next-action":
        allowed.update({"action", "target", "postcondition"})
        action = _required_string(payload, "action")
        if action not in SUPPORTED_SCENARIO_ACTIONS:
            raise ContractError(f"Unsupported scenario-explorer action: {action}")
        target = _required_string(payload, "target")
        _required_mapping(payload, "postcondition")
        _required_string(payload, "reason")
        if action in VALUE_ACTIONS:
            allowed.add("value")
            _validate_value_action_payload(action, target, payload)
        elif action == "drag":
            allowed.update({"deltaX", "deltaY"})
            _validate_drag_payload(payload)
    elif status == "observe-required":
        allowed.update({"neededEvidence"})
        _required_string(payload, "reason")
        _required_string_list(payload, "neededEvidence")
    elif status == "complete":
        allowed.update({"trace"})
        _required_string(payload, "reason")
        _optional_string(payload, "trace")
    else:
        allowed.update({"neededEvidence"})
        _required_string(payload, "reason")
        _optional_string_list(payload, "neededEvidence")
    _reject_unknown(payload, allowed)


def _validate_safety_reviewer(payload: dict[str, object]) -> None:
    allowed = {
        "apiVersion",
        "kind",
        "status",
        "reviewer",
        "traceHash",
        "scenarioHash",
        "locatorHash",
        "blockingFindings",
        "nonBlockingFindings",
        *EXTENSION_FIELDS,
    }
    _reject_unknown(payload, allowed)
    _require_equal(payload, "apiVersion", API_VERSION)
    _require_equal(payload, "kind", "SafetyReviewReport")
    _require_equal(payload, "reviewer", "safety-reviewer")
    status = _string(payload, "status")
    if status not in {"passed", "failed"}:
        raise ContractError(f"safety-reviewer status is invalid: {status}")
    for key in ("traceHash", "scenarioHash", "locatorHash"):
        _required_hash(payload, key)
    blocking = _required_list(payload, "blockingFindings")
    _optional_list(payload, "nonBlockingFindings")
    if status == "passed" and blocking:
        raise ContractError("safety-reviewer passed status requires empty blockingFindings")
    if status == "failed" and not blocking:
        raise ContractError("safety-reviewer failed status requires blockingFindings")


def _validate_failure_diagnoser(payload: dict[str, object]) -> None:
    status = _string(payload, "status")
    if status not in {"diagnosed", "needs-evidence"}:
        raise ContractError(f"failure-diagnoser status is invalid: {status}")
    allowed = {
        "status",
        "summary",
        "evidence",
        "recommendedActions",
        "safeToRerun",
        "reason",
        "neededEvidence",
        "recommendedCommand",
        *EXTENSION_FIELDS,
    }
    if status == "diagnosed":
        allowed.update({"category", "confidence"})
        category = _string(payload, "category")
        if category not in {
            "product-behavior",
            "locator-drift",
            "bridge-protocol",
            "scenario-assertion",
            "environment",
            "evidence-policy",
            "review-gate",
            "unknown",
        }:
            raise ContractError(f"failure-diagnoser category is invalid: {category}")
        _required_number(payload, "confidence")
        _required_string(payload, "summary")
        _required_string_list(payload, "evidence")
        _required_list(payload, "recommendedActions")
        _required_bool(payload, "safeToRerun")
        _optional_recommended_command(payload, allowed={"validate", "observe", "run"})
    else:
        _required_string(payload, "reason")
        _required_string_list(payload, "neededEvidence")
        _required_bool(payload, "safeToRerun")
        command = _required_string(payload, "recommendedCommand")
        if command not in {"observe", "validate"}:
            raise ContractError("failure-diagnoser needs-evidence recommendedCommand must be observe or validate")
    _reject_unknown(payload, allowed)


def _scenario_explorer_plan(payload: dict[str, object]) -> dict[str, object]:
    status = str(payload["status"])
    if status == "next-action":
        required_options = {
            "action": payload["action"],
            "target": payload["target"],
            "postcondition": payload["postcondition"],
        }
        if payload["action"] in VALUE_ACTIONS:
            required_options["value"] = payload["value"]
        elif payload["action"] == "drag":
            required_options["deltaX"] = payload["deltaX"]
            required_options["deltaY"] = payload["deltaY"]
        return {
            "status": "ready",
            "command": "act",
            "requiredOptions": required_options,
        }
    if status == "observe-required":
        return {"status": "ready", "command": "observe", "requiredOptions": {}}
    if status == "complete":
        options: dict[str, object] = {}
        if payload.get("trace"):
            options["trace"] = payload["trace"]
        return {"status": "ready", "command": "export", "requiredOptions": options}
    return {"status": "blocked", "reason": payload["reason"]}


def _safety_reviewer_plan(payload: dict[str, object]) -> dict[str, object]:
    if payload["status"] != "passed":
        return {"status": "blocked", "reason": "safety-reviewer report has blocking findings"}
    return {
        "status": "ready",
        "command": "review",
        "requiresArtifacts": [
            "scenario",
            "locators",
            "safety-report",
            "trace",
            "uniqueness-proof",
        ],
    }


def _failure_diagnoser_plan(payload: dict[str, object]) -> dict[str, object]:
    command = payload.get("recommendedCommand")
    if isinstance(command, str):
        return {"status": "ready", "command": command, "requiredOptions": {}}
    return {"status": "no-command", "reason": payload.get("summary", payload.get("reason", ""))}


def _reject_unknown(payload: dict[str, object], allowed: set[str]) -> None:
    unknown = sorted(set(payload) - allowed)
    if unknown:
        raise ContractError(f"Unexpected field(s): {', '.join(unknown)}")


def _mapping(value: Any, label: str) -> dict[str, object]:
    if not isinstance(value, dict):
        raise ContractError(f"{label} must be a JSON object")
    return value


def _validate_value_action_payload(action: str, target: str, payload: dict[str, object]) -> None:
    if "value" not in payload:
        raise ContractError(f"{action} action requires value")
    value = payload["value"]
    if action == "select":
        if not isinstance(value, str) or not value:
            raise ContractError("select action value must be a non-empty string")
        return
    if isinstance(value, dict):
        if set(value) != {"secretRef"} or not isinstance(value.get("secretRef"), str) or not value["secretRef"]:
            raise ContractError("type action value.secretRef is required for secret values")
        return
    if isinstance(value, str) and value:
        if _looks_sensitive_target(target):
            raise ContractError("type action value must use secretRef for sensitive targets")
        return
    raise ContractError("type action value must be a non-empty string or value.secretRef")


def _validate_drag_payload(payload: dict[str, object]) -> None:
    """Validate a drag vector before converting it into an act plan."""

    delta_x = _required_finite_number(payload, "deltaX")
    delta_y = _required_finite_number(payload, "deltaY")
    if delta_x == 0 and delta_y == 0:
        raise ContractError("drag action requires a non-zero delta")


def _required_finite_number(payload: dict[str, object], key: str) -> int | float:
    if key not in payload:
        raise ContractError(f"Missing required field: {key}")
    value = payload[key]
    if isinstance(value, bool) or not isinstance(value, int | float) or not math.isfinite(value):
        raise ContractError(f"{key} must be a finite number")
    return value


def _looks_sensitive_target(target: str) -> bool:
    normalized = target.replace("-", "_").lower()
    return any(part in normalized for part in _SENSITIVE_TARGET_PARTS)


def _string(payload: dict[str, object], key: str) -> str:
    value = payload.get(key)
    if not isinstance(value, str) or not value:
        raise ContractError(f"{key} must be a non-empty string")
    return value


def _required_string(payload: dict[str, object], key: str) -> str:
    if key not in payload:
        raise ContractError(f"Missing required field: {key}")
    return _string(payload, key)


def _optional_string(payload: dict[str, object], key: str) -> None:
    if key in payload and not isinstance(payload[key], str):
        raise ContractError(f"{key} must be a string")


def _required_mapping(payload: dict[str, object], key: str) -> dict[str, object]:
    if key not in payload:
        raise ContractError(f"Missing required field: {key}")
    value = payload[key]
    if not isinstance(value, dict) or not value:
        raise ContractError(f"{key} must be a non-empty object")
    return value


def _required_list(payload: dict[str, object], key: str) -> list[object]:
    if key not in payload:
        raise ContractError(f"Missing required field: {key}")
    value = payload[key]
    if not isinstance(value, list):
        raise ContractError(f"{key} must be a list")
    return value


def _optional_list(payload: dict[str, object], key: str) -> None:
    if key in payload and not isinstance(payload[key], list):
        raise ContractError(f"{key} must be a list")


def _required_string_list(payload: dict[str, object], key: str) -> None:
    values = _required_list(payload, key)
    if not all(isinstance(item, str) and item for item in values):
        raise ContractError(f"{key} must be a list of non-empty strings")


def _optional_string_list(payload: dict[str, object], key: str) -> None:
    if key not in payload:
        return
    values = _required_list(payload, key)
    if not all(isinstance(item, str) and item for item in values):
        raise ContractError(f"{key} must be a list of non-empty strings")


def _required_bool(payload: dict[str, object], key: str) -> None:
    if not isinstance(payload.get(key), bool):
        raise ContractError(f"{key} must be a boolean")


def _required_number(payload: dict[str, object], key: str) -> None:
    value = payload.get(key)
    if not isinstance(value, int | float) or isinstance(value, bool):
        raise ContractError(f"{key} must be a number")
    if value < 0 or value > 1:
        raise ContractError(f"{key} must be between 0 and 1")


def _required_hash(payload: dict[str, object], key: str) -> None:
    value = _required_string(payload, key)
    if not SHA256_RE.match(value):
        raise ContractError(f"{key} must match sha256:<64 lowercase hex>")


def _require_equal(payload: dict[str, object], key: str, expected: str) -> None:
    value = _required_string(payload, key)
    if value != expected:
        raise ContractError(f"{key} must be {expected}")


def _optional_recommended_command(payload: dict[str, object], *, allowed: set[str]) -> None:
    if "recommendedCommand" not in payload:
        return
    command = _string(payload, "recommendedCommand")
    if command not in allowed:
        raise ContractError(f"recommendedCommand must be one of: {', '.join(sorted(allowed))}")
