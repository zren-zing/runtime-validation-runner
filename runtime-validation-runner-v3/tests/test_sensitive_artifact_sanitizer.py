from __future__ import annotations

import json
from pathlib import Path
from typing import Any


class SensitiveBackend:
    def state(self) -> dict[str, Any]:
        return {
            "currentPage": "page.home",
            "bridgeSessionId": "session-private-123",
            "machinePath": r"C:\Users\operator\AppData\Local\client\client.log",
        }

    def tree(self) -> dict[str, Any]:
        return {
            "page": "page.home",
            "elements": [
                {
                    "testId": "camera.tile",
                    "objectName": "camera.tile",
                    "role": "button",
                    "cameraId": "camera-private-314159",
                    "qobjectAddress": "CameraService(0x000001A2B3C4D5E6)",
                }
            ],
        }

    def logs(self, *, tail_lines: int) -> dict[str, Any]:
        del tail_lines
        return {"lines": []}


def _serialized(value: Any) -> str:
    return json.dumps(value, sort_keys=True)


def test_sanitizer_removes_local_and_business_identifiers_without_losing_structure() -> None:
    from rvr_v3.sanitizer import sanitize_artifact

    raw_values = {
        "local_path": r"C:\Users\operator\AppData\Local\client\client.log",
        "mac": "AA:BB:CC:DD:EE:FF",
        "hardware": "hardware-node-42",
        "endpoint": "wss://10.20.30.40:9443/private/events",
        "qobject": "ShortcutService(0x000001A2B3C4D5E6)",
        "camera": "camera-instance-314159",
        "favorite": "favorite-instance-271828",
        "trace": "trace-instance-161803",
        "unknown": "tenant-private-value-8675309",
    }
    payload: dict[str, Any] = {
        "action": {"action": "click", "target": "login.submit"},
        "actionResult": {
            "currentPage": "page.home",
            "apiOutcome": {
                "endpoint": raw_values["endpoint"],
                "traceId": raw_values["trace"],
                "response": {"opaqueVendorPayload": raw_values["unknown"]},
            },
        },
        "postActionState": {
            "currentPage": "page.home",
            "bridgeSessionId": "local-session-123",
            "machinePath": raw_values["local_path"],
            "macAddress": raw_values["mac"],
            "hardwareId": raw_values["hardware"],
        },
        "postActionTree": {
            "page": "page.home",
            "elements": [
                {
                    "testId": "camera.tile",
                    "objectName": "camera.tile",
                    "role": "button",
                    "cameraId": raw_values["camera"],
                    "favoriteId": raw_values["favorite"],
                    "qobjectAddress": raw_values["qobject"],
                },
                {
                    "testId": raw_values["trace"],
                    "objectName": raw_values["camera"],
                    "role": "button",
                    "target": raw_values["favorite"],
                },
            ],
        },
        "logTail": {
            "sources": [
                {
                    "name": "app",
                    "lines": [
                        "client path=" + raw_values["local_path"],
                        "adapter=" + raw_values["mac"],
                        "service=" + raw_values["qobject"],
                        "cameraId=" + raw_values["camera"],
                    ],
                }
            ]
        },
    }

    sanitized = sanitize_artifact(payload, redact_common_fields=True)
    serialized = _serialized(sanitized)

    for raw_value in raw_values.values():
        assert raw_value not in serialized
    assert "local-session-123" not in serialized
    assert sanitized["action"] == {"action": "click", "target": "login.submit"}
    assert sanitized["actionResult"]["currentPage"] == "page.home"
    assert sanitized["postActionState"]["currentPage"] == "page.home"
    assert sanitized["postActionTree"]["page"] == "page.home"
    assert sanitized["postActionTree"]["elements"][0]["testId"] == "camera.tile"
    assert sanitized["postActionTree"]["elements"][0]["objectName"] == "camera.tile"
    assert sanitized["postActionTree"]["elements"][0]["role"] == "button"


def test_sanitizer_redacts_nested_log_and_api_text_patterns() -> None:
    from rvr_v3.sanitizer import sanitize_artifact

    raw_values = [
        "basic-credential-value",
        "cookie-session-value",
        r"C:\ProgramData\client\runtime.log",
        "11:22:33:44:55:66",
        "ServiceObject(0x00000123456789AB)",
        "favorite-private-42",
    ]
    payload = {
        "logTail": {
            "sources": [
                {
                    "name": "app",
                    "lines": [
                        "Authorization: Basic basic-credential-value",
                        "Cookie: sid=cookie-session-value",
                        r"runtimePath=C:\ProgramData\client\runtime.log",
                        "adapter=11:22:33:44:55:66",
                        "service=ServiceObject(0x00000123456789AB)",
                        "favoriteId=favorite-private-42",
                    ],
                }
            ]
        },
        "apiOutcome": {
            "status": "succeeded",
            "statusCode": 200,
            "request": {
                "headers": {"Authorization": "Basic basic-credential-value"},
                "body": {"unclassified": "cookie-session-value"},
            },
        },
    }

    sanitized = sanitize_artifact(payload, redact_common_fields=True)
    serialized = _serialized(sanitized)

    for raw_value in raw_values:
        assert raw_value not in serialized
    assert sanitized["apiOutcome"]["status"] == "succeeded"
    assert sanitized["apiOutcome"]["statusCode"] == 200
    assert sanitized["logTail"]["sources"][0]["name"] == "app"


def test_sanitizer_preserves_declared_structural_result_fields_only() -> None:
    from rvr_v3.sanitizer import REDACTED_SECRET_MARKER, sanitize_artifact

    payload = {
        "actionResult": {
            "ok": True,
            "message": "completed",
            "status": "succeeded",
            "loading": False,
            "registryConfigured": True,
            "activeInstanceCount": 2,
            "unknownText": "tenant-private-value-8675309",
            "unknownNumber": 8675309,
        },
        "postcondition": {"property": "visible", "equals": False},
        "state": {"loading": True, "registryConfigured": False, "activeInstanceCount": 3},
    }

    sanitized = sanitize_artifact(payload, redact_common_fields=True)

    assert sanitized["actionResult"] == {
        "ok": True,
        "message": "completed",
        "status": "succeeded",
        "loading": False,
        "registryConfigured": True,
        "activeInstanceCount": 2,
        "unknownText": REDACTED_SECRET_MARKER,
        "unknownNumber": REDACTED_SECRET_MARKER,
    }
    assert sanitized["postcondition"] == {"property": "visible", "equals": False}
    assert sanitized["state"] == {"loading": True, "registryConfigured": False, "activeInstanceCount": 3}


def test_live_feedback_and_trace_preserve_safe_result_semantics(tmp_path: Path) -> None:
    from rvr_v3.runner import _live_feedback_payload
    from rvr_v3.trace import write_trace

    backend = SensitiveBackend()
    feedback = _live_feedback_payload(
        automation_root=tmp_path,
        backend=backend,
        runtime_config={},
        action_entry={"action": "click", "target": "login.submit"},
        action_result={
            "ok": True,
            "message": "completed",
            "loading": False,
            "registryConfigured": True,
            "activeInstanceCount": 1,
        },
        step={"postcondition": {"property": "visible", "equals": True}},
    )
    trace = write_trace(
        tmp_path / "trace.json",
        run_id="run-001",
        scenario_id="scenario.login",
        status="passed",
        proof_mode="live",
        entries=[
            {
                "action": "click",
                "result": {"ok": True, "message": "completed", "activeInstanceCount": 1},
                "postcondition": {"property": "visible", "equals": True},
            }
        ],
    )

    assert feedback["actionResult"] == {
        "ok": True,
        "message": "completed",
        "loading": False,
        "registryConfigured": True,
        "activeInstanceCount": 1,
    }
    assert feedback["postcondition"] == {"property": "visible", "equals": True}
    assert trace["entries"][0]["result"] == {
        "ok": True,
        "message": "completed",
        "activeInstanceCount": 1,
    }


def test_evidence_bundle_sanitizes_at_the_exportable_write_boundary(tmp_path: Path) -> None:
    from rvr_v3.evidence import EvidenceBundle

    bundle = EvidenceBundle.create(tmp_path / "evidence", run_id="run-001")
    artifact_path = bundle.write_sanitized_artifact(
        "state.json",
        {
            "currentPage": "page.home",
            "machinePath": r"C:\Users\operator\private.log",
            "cameraId": "camera-private-42",
        },
    )
    artifact = json.loads(artifact_path.read_text(encoding="utf-8"))
    serialized = _serialized(artifact)

    assert artifact["currentPage"] == "page.home"
    assert r"C:\Users\operator\private.log" not in serialized
    assert "camera-private-42" not in serialized


def test_observe_and_live_feedback_use_the_shared_sanitizer(tmp_path: Path) -> None:
    from rvr_v3.runner import _live_feedback_payload, observe

    backend = SensitiveBackend()
    result = observe(
        automation_root=tmp_path,
        output_dir=tmp_path / "build",
        backend=backend,
    )
    run_dir = Path(result["summaryPath"]).parent
    observed_state = json.loads((run_dir / "sanitized" / "state.json").read_text(encoding="utf-8"))
    observed_tree = json.loads((run_dir / "sanitized" / "tree.json").read_text(encoding="utf-8"))
    feedback = _live_feedback_payload(
        automation_root=tmp_path,
        backend=backend,
        runtime_config={},
        action_entry={"action": "click", "target": "login.submit"},
        action_result={
            "currentPage": "page.home",
            "apiOutcome": {"endpoint": "wss://192.0.2.10:9443/private/events"},
        },
        step={},
    )
    serialized = _serialized({"state": observed_state, "tree": observed_tree, "feedback": feedback})

    assert "session-private-123" not in serialized
    assert "camera-private-314159" not in serialized
    assert "192.0.2.10" not in serialized
    assert observed_state["currentPage"] == "page.home"
    assert observed_tree["page"] == "page.home"
    assert feedback["action"] == {"action": "click", "target": "login.submit"}


def test_error_data_and_diagnostics_fail_closed_for_nested_sensitive_values(tmp_path: Path) -> None:
    from rvr_v3.diagnostics import write_diagnosis
    from rvr_v3.runner import _sanitize_error_data
    from rvr_v3.trace import write_trace

    local_path = r"C:\Users\operator\AppData\Local\client\client.log"
    endpoint = "https://192.0.2.20:8443/private/api"
    qobject = "FailureService(0x00000123456789AB)"
    error_data = _sanitize_error_data(
        {
            "message": f"request failed endpoint={endpoint}",
            "data": {
                "machinePath": local_path,
                "serviceAddress": qobject,
                "opaque": "unknown-private-value",
            },
        }
    )

    root = tmp_path / "automation"
    result = write_diagnosis(
        automation_root=root,
        failure_context={
            "failedCommand": "run",
            "error": f"request failed at {local_path} endpoint={endpoint}",
            "evidencePaths": [
                "sanitized/state.json",
                local_path,
                "sanitized/camera-private-42.json",
            ],
        },
        subagent_report={
            "status": "diagnosed",
            "category": "environment",
            "confidence": 0.8,
            "summary": f"service={qobject}",
            "evidence": ["sanitized/state.json"],
            "recommendedActions": [
                {"owner": "scenario-author", "action": "Collect a fresh redacted observation."}
            ],
            "safeToRerun": True,
        },
        output_dir="diagnostics",
    )
    diagnosis = json.loads(Path(result["diagnosisPath"]).read_text(encoding="utf-8"))
    trace_path = tmp_path / "trace.json"
    trace = write_trace(
        trace_path,
        run_id="run-001",
        scenario_id="scenario.login",
        status="passed",
        proof_mode="live",
        entries=[
            {
                "action": "wait",
                "condition": {"target": "camera-private-42", "equals": "favorite-private-7"},
            },
            {"action": "click", "target": "trace-private-9"},
        ],
    )
    serialized = _serialized({"errorData": error_data, "diagnosis": diagnosis, "trace": trace})

    for raw_value in (
        local_path,
        endpoint,
        qobject,
        "unknown-private-value",
        "camera-private-42",
        "favorite-private-7",
        "trace-private-9",
    ):
        assert raw_value not in serialized
    assert diagnosis["failedCommand"] == "run"
    assert diagnosis["status"] == "diagnosed"
    assert diagnosis["evidencePaths"] == ["sanitized/state.json", "[REDACTED_SECRET]", "[REDACTED_SECRET]"]
