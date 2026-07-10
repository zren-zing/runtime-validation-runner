from __future__ import annotations

import json
from pathlib import Path
from typing import Mapping, Sequence


FEEDBACK_API_VERSION = "client-automation-feedback.v1"


def feedback_event(
    *,
    event_id: str,
    scenario_id: str,
    step_id: str,
    action: str,
    target: str,
    status: str,
    reason: str,
    requested_mapper_action: str,
    severity: str = "blocking",
) -> dict[str, object]:
    return {
        "eventId": event_id,
        "scenarioId": scenario_id,
        "scenarioStepId": step_id,
        "action": action,
        "target": target,
        "status": status,
        "severity": severity,
        "reason": reason,
        "requestedMapperAction": requested_mapper_action,
        "candidateHints": [],
        "evidence": [],
    }


def feedback_payload(
    *,
    scenario_id: str,
    run_id: str,
    window_binding_id: str,
    source_hashes: Mapping[str, str],
    events: Sequence[Mapping[str, object]],
) -> dict[str, object]:
    return {
        "apiVersion": FEEDBACK_API_VERSION,
        "scenarioId": scenario_id,
        "runId": run_id,
        "windowBindingId": window_binding_id,
        "sourceHashes": dict(source_hashes),
        "events": list(events),
    }


def write_feedback(
    output: Path,
    *,
    scenario_id: str,
    run_id: str,
    window_binding_id: str,
    source_hashes: Mapping[str, str],
    events: Sequence[Mapping[str, object]],
) -> None:
    payload_json = json.dumps(
        feedback_payload(
            scenario_id=scenario_id,
            run_id=run_id,
            window_binding_id=window_binding_id,
            source_hashes=source_hashes,
            events=events,
        ),
        sort_keys=True,
        indent=2,
        allow_nan=False,
    )
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(payload_json, encoding="utf-8")
