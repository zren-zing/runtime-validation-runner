from __future__ import annotations

import json
from pathlib import Path
from typing import Mapping


FEEDBACK_API_VERSION = "client-automation-feedback.v1"
MAP_PATCH_API_VERSION = "client-automation-map-patch.v1"
POINTER_FALLBACK_ACTIONS = frozenset({"click", "fill", "drag", "type", "right_click", "double_click"})


def load_feedback(path: Path) -> tuple[Mapping[str, object], dict[str, str] | None]:
    if not path.is_file():
        return {}, {"path": str(path), "message": "feedback file is missing"}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        return {}, {"path": str(path), "message": f"invalid feedback: {exc}"}
    if not isinstance(payload, Mapping):
        return {}, {"path": str(path), "message": "feedback root must be a JSON object"}
    if payload.get("apiVersion") != FEEDBACK_API_VERSION:
        return {}, {"path": str(path), "message": "unsupported feedback apiVersion"}
    if not isinstance(payload.get("runId"), str) or not payload["runId"]:
        return {}, {"path": str(path), "message": "feedback requires runId"}
    if not isinstance(payload.get("scenarioId"), str) or not payload["scenarioId"]:
        return {}, {"path": str(path), "message": "feedback requires scenarioId"}
    if not isinstance(payload.get("events"), list):
        return {}, {"path": str(path), "message": "feedback events must be a list"}
    return payload, None


def map_patch_from_feedback(feedback: Mapping[str, object]) -> dict[str, object]:
    events = feedback.get("events", [])
    changes: list[dict[str, object]] = []
    if isinstance(events, list):
        for event in events:
            if not isinstance(event, Mapping) or not _is_mapping_event(event):
                continue
            changes.append(_change_from_event(len(changes) + 1, event))
    return {
        "apiVersion": MAP_PATCH_API_VERSION,
        "feedbackRunId": feedback.get("runId"),
        "scenarioId": feedback.get("scenarioId"),
        "windowBindingId": feedback.get("windowBindingId"),
        "changes": changes,
    }


def _is_mapping_event(event: Mapping[str, object]) -> bool:
    discriminator = event.get("kind", event.get("type"))
    return discriminator in {None, "Mapping"}


def _change_from_event(index: int, event: Mapping[str, object]) -> dict[str, object]:
    if _is_pointer_fallback_event(event):
        return _fallback_change_from_event(index, event)
    return {
        "changeId": f"change-{index:03d}",
        "type": "capture-required",
        "reviewState": "generated",
        "sourceEventId": event.get("eventId"),
        "scenarioStepId": event.get("scenarioStepId"),
        "target": event.get("target"),
        "action": event.get("action"),
        "status": event.get("status"),
        "severity": event.get("severity"),
        "reason": event.get("reason"),
        "requestedMapperAction": event.get("requestedMapperAction"),
        "candidateHints": list(event.get("candidateHints", [])) if isinstance(event.get("candidateHints"), list) else [],
        "evidence": list(event.get("evidence", [])) if isinstance(event.get("evidence"), list) else [],
    }


def _is_pointer_fallback_event(event: Mapping[str, object]) -> bool:
    action = str(event.get("action") or "")
    status = str(event.get("status") or "")
    reason = str(event.get("reason") or "")
    return action in POINTER_FALLBACK_ACTIONS and (
        status in {"physical-input-required", "uia-action-required"}
        or reason in {"uia-action-unsupported", "uia-action-required"}
    )


def _fallback_change_from_event(index: int, event: Mapping[str, object]) -> dict[str, object]:
    action = str(event.get("action") or "")
    target = str(event.get("target") or "")
    return {
        **_change_common_fields(index, event),
        "type": "fallback-candidate",
        "vision": _vision_candidate(event, target),
        "pointer": _pointer_candidate(action),
        "uiaRemediation": _uia_remediation(target, action),
    }


def _change_common_fields(index: int, event: Mapping[str, object]) -> dict[str, object]:
    return {
        "changeId": f"change-{index:03d}",
        "reviewState": "generated",
        "sourceEventId": event.get("eventId"),
        "scenarioStepId": event.get("scenarioStepId"),
        "target": event.get("target"),
        "action": event.get("action"),
        "status": event.get("status"),
        "severity": event.get("severity"),
        "reason": event.get("reason"),
        "requestedMapperAction": event.get("requestedMapperAction"),
        "candidateHints": list(event.get("candidateHints", [])) if isinstance(event.get("candidateHints"), list) else [],
        "evidence": list(event.get("evidence", [])) if isinstance(event.get("evidence"), list) else [],
    }


def _vision_candidate(event: Mapping[str, object], target: str) -> dict[str, object]:
    hint = _first_hint_for_driver(event, "vision")
    selectors = hint.get("selectors") if isinstance(hint.get("selectors"), Mapping) else {}
    confidence = hint.get("confidence", 0.9)
    return {
        "target": target,
        "selectors": dict(selectors),
        "minConfidence": confidence if isinstance(confidence, (int, float)) and not isinstance(confidence, bool) else 0.9,
        "reviewState": "generated",
    }


def _pointer_candidate(action: str) -> dict[str, object]:
    return {
        "operation": action,
        "source": "vision",
        "reviewState": "generated",
        "preconditions": {
            "requireReviewedVision": True,
            "requireTargetWindowBinding": True,
            "requireUniqueMatch": True,
            "recaptureBeforeAction": True,
            "failClosed": True,
        },
        "postconditions": {
            "assertion": "visible",
            "failClosed": True,
        },
    }


def _uia_remediation(target: str, action: str) -> dict[str, object]:
    return {
        "target": target,
        "action": action,
        "required": {
            "AutomationId": target,
            "ControlType": _remediation_control_type(action),
            "Name": target,
            "enabled": True,
            "visible": True,
            "bounds": "non-empty target-window bounds",
            "patterns": _remediation_patterns(action),
        },
    }


def _first_hint_for_driver(event: Mapping[str, object], driver: str) -> Mapping[str, object]:
    hints = event.get("candidateHints", [])
    if not isinstance(hints, list):
        return {}
    for hint in hints:
        if isinstance(hint, Mapping) and hint.get("driver") == driver:
            return hint
    return {}


def _remediation_control_type(action: str) -> str:
    if action in {"fill", "type"}:
        return "Edit"
    return "Button"


def _remediation_patterns(action: str) -> list[str]:
    if action == "click":
        return ["InvokePattern"]
    if action in {"fill", "type"}:
        return ["ValuePattern", "TextPattern"]
    return ["InvokePattern"]
