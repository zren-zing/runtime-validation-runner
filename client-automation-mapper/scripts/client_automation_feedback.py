from __future__ import annotations

import json
from pathlib import Path
from typing import Mapping


FEEDBACK_API_VERSION = "client-automation-feedback.v1"
MAP_PATCH_API_VERSION = "client-automation-map-patch.v1"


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
