from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest
import yaml

from rvr_v3.cli import main
from rvr_v3.diagnostics import DiagnosisError, write_diagnosis
from rvr_v3.review import _canonical_digest, _scenario_hash_payload
from rvr_v3.subagent_contracts import ContractError
from rvr_v3.subagent_workflow import SubAgentIO, WorkflowError, author


API_VERSION = "runtime-validation-runner-v3/v1"


def test_diagnose_validates_failure_diagnoser_output_before_write(tmp_path: Path) -> None:
    root = tmp_path / "automation"
    output_dir = root / "diagnostics"

    with pytest.raises(ContractError, match="summary"):
        write_diagnosis(
            automation_root=root,
            failure_context=failure_context(),
            subagent_report={"status": "diagnosed", "category": "environment", "confidence": 0.8},
            output_dir=output_dir.relative_to(root),
        )

    assert not (output_dir / "failure-diagnosis.json").exists()


def test_diagnose_writes_diagnosis_artifact(tmp_path: Path) -> None:
    root = tmp_path / "automation"
    output_dir = root / "diagnostics"

    result = write_diagnosis(
        automation_root=root,
        failure_context={
            **failure_context(),
            "error": "run failed with token abc123 and password hunter2",
            "details": {"apiKey": "raw-key-value"},
        },
        subagent_report=diagnosis_report(recommended_command="observe"),
        output_dir=output_dir.relative_to(root),
    )

    artifact_path = output_dir / "failure-diagnosis.json"
    artifact = read_json(artifact_path)
    serialized = json.dumps(artifact, sort_keys=True)
    assert result == {
        "diagnosisPath": str(artifact_path),
        "status": "diagnosed",
        "safeToRerun": True,
        "recommendedCommand": "observe",
    }
    assert artifact["kind"] == "FailureDiagnosis"
    assert artifact["failedCommand"] == "run"
    assert artifact["safeToRerun"] is True
    assert artifact["evidencePaths"] == ["sanitized/state.json", "restricted/run.log"]
    assert artifact["diagnosis"]["summary"] == "Fixture state did not satisfy the reviewed scenario."
    assert "abc123" not in serialized
    assert "hunter2" not in serialized
    assert "raw-key-value" not in serialized
    assert "[REDACTED_SECRET]" in serialized


def test_diagnose_never_executes_mutating_action(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = tmp_path / "automation"
    output_dir = root / "diagnostics"

    def forbidden_act(**_kwargs: Any) -> dict[str, Any]:
        raise AssertionError("diagnosis writer must not execute runner.act")

    monkeypatch.setattr("rvr_v3.runner.act", forbidden_act)

    with pytest.raises(ContractError, match="recommendedCommand"):
        write_diagnosis(
            automation_root=root,
            failure_context=failure_context(failed_command="act"),
            subagent_report=diagnosis_report(recommended_command="act"),
            output_dir=output_dir.relative_to(root),
        )

    assert not (output_dir / "failure-diagnosis.json").exists()


def test_diagnose_cli_writes_artifact_and_rejects_duplicate_keys(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    root = tmp_path / "automation"
    context_path = write_json(root / "failure-context.json", failure_context())
    report_path = write_json(root / "diagnosis.json", diagnosis_report(recommended_command="validate"))
    output_dir = root / "diagnostics"

    status = main(
        [
            "diagnose",
            "--automation-root",
            str(root),
            "--failure-context",
            str(context_path.relative_to(root)),
            "--subagent-report",
            str(report_path.relative_to(root)),
            "--output-dir",
            str(output_dir.relative_to(root)),
            "--json",
        ]
    )

    payload = json.loads(capsys.readouterr().out)
    assert status == 0
    assert payload["ok"] is True
    assert payload["command"] == "diagnose"
    assert Path(payload["diagnosisPath"]).is_file()

    duplicate_report = root / "duplicate-diagnosis.json"
    duplicate_report.write_text('{"status":"diagnosed","status":"diagnosed"}\n', encoding="utf-8")

    status = main(
        [
            "diagnose",
            "--automation-root",
            str(root),
            "--failure-context",
            str(context_path.relative_to(root)),
            "--subagent-report",
            str(duplicate_report.relative_to(root)),
            "--output-dir",
            str(output_dir.relative_to(root)),
            "--json",
        ]
    )

    payload = json.loads(capsys.readouterr().out)
    assert status == 1
    assert payload["ok"] is False
    assert payload["error"] == "Duplicate key in file: duplicate-diagnosis.json"


def test_diagnose_cli_rejects_duplicate_failure_context_key(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    root = tmp_path / "automation"
    context_path = root / "failure-context.json"
    context_path.parent.mkdir(parents=True, exist_ok=True)
    context_path.write_text(
        '{"failedCommand":"run","failedCommand":"review","error":"failed"}\n',
        encoding="utf-8",
    )
    report_path = write_json(root / "diagnosis.json", diagnosis_report())
    output_dir = root / "diagnostics"

    status = main(
        [
            "diagnose",
            "--automation-root",
            str(root),
            "--failure-context",
            str(context_path.relative_to(root)),
            "--subagent-report",
            str(report_path.relative_to(root)),
            "--output-dir",
            str(output_dir.relative_to(root)),
            "--json",
        ]
    )

    payload = json.loads(capsys.readouterr().out)
    assert status == 1
    assert payload["ok"] is False
    assert payload["error"] == "Duplicate key in file: failure-context.json"
    assert not (output_dir / "failure-diagnosis.json").exists()


@pytest.mark.parametrize(
    ("option", "path_arg"),
    [
        ("--failure-context", "../failure-context.json"),
        ("--subagent-report", "../diagnosis.json"),
    ],
)
def test_diagnose_cli_rejects_path_escape(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    option: str,
    path_arg: str,
) -> None:
    root = tmp_path / "automation"
    context_path = write_json(root / "failure-context.json", failure_context())
    report_path = write_json(root / "diagnosis.json", diagnosis_report())
    args = {
        "--failure-context": str(context_path.relative_to(root)),
        "--subagent-report": str(report_path.relative_to(root)),
    }
    args[option] = path_arg

    status = main(
        [
            "diagnose",
            "--automation-root",
            str(root),
            "--failure-context",
            args["--failure-context"],
            "--subagent-report",
            args["--subagent-report"],
            "--output-dir",
            "diagnostics",
            "--json",
        ]
    )

    payload = json.loads(capsys.readouterr().out)
    assert status == 2
    assert payload["ok"] is False
    assert payload["error"] == f"Path escapes automation root: {path_arg}"


@pytest.mark.parametrize(
    ("option", "missing_name", "expected_status"),
    [
        ("--failure-context", "missing-context.json", 1),
        ("--subagent-report", "missing-diagnosis.json", 1),
    ],
)
def test_diagnose_cli_reports_missing_input_file(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    option: str,
    missing_name: str,
    expected_status: int,
) -> None:
    root = tmp_path / "automation"
    context_path = write_json(root / "failure-context.json", failure_context())
    report_path = write_json(root / "diagnosis.json", diagnosis_report())
    args = {
        "--failure-context": str(context_path.relative_to(root)),
        "--subagent-report": str(report_path.relative_to(root)),
    }
    args[option] = missing_name

    status = main(
        [
            "diagnose",
            "--automation-root",
            str(root),
            "--failure-context",
            args["--failure-context"],
            "--subagent-report",
            args["--subagent-report"],
            "--output-dir",
            "diagnostics",
            "--json",
        ]
    )

    payload = json.loads(capsys.readouterr().out)
    assert status == expected_status
    assert payload["ok"] is False
    assert payload["error"] == f"File not found: {missing_name}"


@pytest.mark.parametrize(
    ("context", "message"),
    [
        ("not-a-mapping", "failure_context must be a JSON object"),
        ({}, "failedCommand must be a non-empty string"),
        ({"failedCommand": "", "error": "failed"}, "failedCommand must be a non-empty string"),
        ({"failedCommand": "run"}, "error must be a non-empty string"),
        ({"failedCommand": "run", "error": ""}, "error must be a non-empty string"),
        (
            {"failedCommand": "run", "error": "failed", "evidencePaths": ["state.json", 7]},
            "evidencePaths must be a list of strings",
        ),
        (
            {"failedCommand": "run", "error": "failed", "safeToRerun": "yes"},
            "safeToRerun must be a boolean",
        ),
    ],
)
def test_write_diagnosis_rejects_bad_failure_context(
    tmp_path: Path,
    context: object,
    message: str,
) -> None:
    root = tmp_path / "automation"
    output_dir = root / "diagnostics"

    with pytest.raises(DiagnosisError, match=message):
        write_diagnosis(
            automation_root=root,
            failure_context=context,  # type: ignore[arg-type]
            subagent_report=diagnosis_report(),
            output_dir=output_dir.relative_to(root),
        )

    assert not (output_dir / "failure-diagnosis.json").exists()


def test_diagnose_cli_rejects_bad_failure_context_schema(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    root = tmp_path / "automation"
    context_path = write_json(root / "failure-context.json", {"failedCommand": "", "error": "failed"})
    report_path = write_json(root / "diagnosis.json", diagnosis_report())
    output_dir = root / "diagnostics"

    status = main(
        [
            "diagnose",
            "--automation-root",
            str(root),
            "--failure-context",
            str(context_path.relative_to(root)),
            "--subagent-report",
            str(report_path.relative_to(root)),
            "--output-dir",
            str(output_dir.relative_to(root)),
            "--json",
        ]
    )

    payload = json.loads(capsys.readouterr().out)
    assert status == 2
    assert payload["ok"] is False
    assert payload["error"] == "failedCommand must be a non-empty string"
    assert not (output_dir / "failure-diagnosis.json").exists()


def test_author_writes_diagnosis_when_act_fails(tmp_path: Path) -> None:
    root, locators, runtime, fixture, output_dir = arrange_author_root(tmp_path)
    subagent = DiagnosingSubAgentIO(
        scenario_responses=[
            {
                **next_focus_payload(),
                "target": "login.missing",
                "postcondition": {
                    "target": "login.missing",
                    "property": "focused",
                    "equals": True,
                },
            }
        ],
        failure_response=diagnosis_report(recommended_command="observe", category="locator-drift"),
    )

    with pytest.raises(WorkflowError, match="diagnosis artifact"):
        author(
            automation_root=root,
            goal="Focus username with token abc123",
            locators=locators.relative_to(root),
            runtime_config=runtime.relative_to(root),
            fixture=fixture.relative_to(root),
            output_dir=output_dir.relative_to(root),
            subagent_io=subagent,
        )

    diagnosis = read_json(output_dir / "diagnostics" / "failure-diagnosis.json")
    request_roles = [request["role"] for request in subagent.requests]
    failure_prompt = subagent.requests[-1]["prompt"]
    assert request_roles == ["scenario-explorer", "failure-diagnoser"]
    assert failure_prompt["failureContext"]["failedCommand"] == "act"
    assert diagnosis["failedCommand"] == "act"
    assert diagnosis["diagnosis"]["recommendedCommand"] == "observe"
    assert "login.missing" in diagnosis["error"]
    assert "abc123" not in json.dumps(diagnosis, sort_keys=True)


def test_author_writes_diagnosis_when_review_gate_fails(tmp_path: Path) -> None:
    root, locators, runtime, fixture, output_dir = arrange_author_root(tmp_path)
    subagent = DiagnosingSubAgentIO(
        scenario_responses=[next_focus_payload(), complete_payload()],
        safety_status="failed",
        safety_blocking_findings=[{"severity": "high", "message": "Unsafe generated cleanup."}],
        failure_response=diagnosis_report(
            recommended_command="validate",
            category="review-gate",
            summary="Safety review blocked the generated artifact.",
            safe_to_rerun=False,
        ),
    )

    with pytest.raises(WorkflowError, match="diagnosis artifact"):
        author(
            automation_root=root,
            goal="Focus username",
            locators=locators.relative_to(root),
            runtime_config=runtime.relative_to(root),
            fixture=fixture.relative_to(root),
            output_dir=output_dir.relative_to(root),
            subagent_io=subagent,
        )

    diagnosis = read_json(output_dir / "diagnostics" / "failure-diagnosis.json")
    request_roles = [request["role"] for request in subagent.requests]
    assert request_roles == [
        "scenario-explorer",
        "scenario-explorer",
        "safety-reviewer",
        "failure-diagnoser",
    ]
    assert diagnosis["failedCommand"] == "safety-review"
    assert diagnosis["safeToRerun"] is False
    assert diagnosis["diagnosis"]["category"] == "review-gate"
    assert any(path.endswith("safety-review-failure.json") for path in diagnosis["evidencePaths"])
    assert (output_dir / "review" / "safety-review-failure.json").is_file()
    assert subagent.requests[-1]["prompt"]["failureContext"]["safeToRerun"] is False


def test_author_writes_diagnosis_when_review_fails(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from rvr_v3.review import ReviewError

    root, locators, runtime, fixture, output_dir = arrange_author_root(tmp_path)
    subagent = DiagnosingSubAgentIO(
        scenario_responses=[next_focus_payload(), complete_payload()],
        failure_response=diagnosis_report(
            recommended_command="validate",
            category="review-gate",
            summary="Review promotion rejected generated artifacts.",
        ),
    )

    def fail_review(**_kwargs: Any) -> dict[str, Any]:
        raise ReviewError("Review promotion failed with token abc123", status=2)

    monkeypatch.setattr("rvr_v3.subagent_workflow.promote_review", fail_review)

    with pytest.raises(WorkflowError, match="diagnosis artifact"):
        author(
            automation_root=root,
            goal="Focus username",
            locators=locators.relative_to(root),
            runtime_config=runtime.relative_to(root),
            fixture=fixture.relative_to(root),
            output_dir=output_dir.relative_to(root),
            subagent_io=subagent,
        )

    diagnosis = read_json(output_dir / "diagnostics" / "failure-diagnosis.json")
    assert diagnosis["failedCommand"] == "review"
    assert diagnosis["diagnosis"]["category"] == "review-gate"
    assert "abc123" not in json.dumps(diagnosis, sort_keys=True)
    assert [request["role"] for request in subagent.requests][-1] == "failure-diagnoser"


def test_author_writes_diagnosis_when_run_fails(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from rvr_v3.runner import RunnerError

    root, locators, runtime, fixture, output_dir = arrange_author_root(tmp_path)
    subagent = DiagnosingSubAgentIO(
        scenario_responses=[next_focus_payload(), complete_payload()],
        failure_response=diagnosis_report(
            recommended_command="observe",
            category="scenario-assertion",
            summary="Reviewed fixture run failed.",
        ),
    )

    def fail_run(**_kwargs: Any) -> dict[str, Any]:
        raise RunnerError("Reviewed run failed with password hunter2", status=1)

    monkeypatch.setattr("rvr_v3.runner.run", fail_run)

    with pytest.raises(WorkflowError, match="diagnosis artifact"):
        author(
            automation_root=root,
            goal="Focus username",
            locators=locators.relative_to(root),
            runtime_config=runtime.relative_to(root),
            fixture=fixture.relative_to(root),
            output_dir=output_dir.relative_to(root),
            subagent_io=subagent,
        )

    diagnosis = read_json(output_dir / "diagnostics" / "failure-diagnosis.json")
    assert diagnosis["failedCommand"] == "run"
    assert diagnosis["diagnosis"]["category"] == "scenario-assertion"
    assert "hunter2" not in json.dumps(diagnosis, sort_keys=True)
    assert [request["role"] for request in subagent.requests][-1] == "failure-diagnoser"


def test_author_writes_diagnosis_when_release_gate_fails(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from rvr_v3.release_gate import ReleaseGateError

    root, locators, runtime, fixture, output_dir = arrange_author_root(tmp_path)
    subagent = DiagnosingSubAgentIO(
        scenario_responses=[next_focus_payload(), complete_payload()],
        failure_response=diagnosis_report(
            recommended_command="run",
            category="environment",
            summary="Release gate rejected fixture result.",
        ),
    )

    def fail_release_gate(**_kwargs: Any) -> dict[str, Any]:
        raise ReleaseGateError("release-gate failed with api_key abc123", status=2)

    monkeypatch.setattr("rvr_v3.subagent_workflow.release_gate", fail_release_gate)

    with pytest.raises(WorkflowError, match="diagnosis artifact"):
        author(
            automation_root=root,
            goal="Focus username",
            locators=locators.relative_to(root),
            runtime_config=runtime.relative_to(root),
            fixture=fixture.relative_to(root),
            output_dir=output_dir.relative_to(root),
            subagent_io=subagent,
        )

    diagnosis = read_json(output_dir / "diagnostics" / "failure-diagnosis.json")
    assert diagnosis["failedCommand"] == "release-gate"
    assert diagnosis["safeToRerun"] is False
    assert diagnosis["diagnosis"]["recommendedCommand"] == "run"
    assert "abc123" not in json.dumps(diagnosis, sort_keys=True)
    assert subagent.requests[-1]["prompt"]["failureContext"]["safeToRerun"] is False
    assert [request["role"] for request in subagent.requests][-1] == "failure-diagnoser"


def test_author_release_gate_uses_existing_reviewed_run_result(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root, locators, runtime, fixture, output_dir = arrange_author_root(tmp_path)
    subagent = DiagnosingSubAgentIO(scenario_responses=[next_focus_payload(), complete_payload()])
    real_run = __import__("rvr_v3.runner", fromlist=["run"]).run
    calls: list[dict[str, Any]] = []

    def counted_run(**kwargs: Any) -> dict[str, Any]:
        calls.append(kwargs)
        return real_run(**kwargs)

    def forbidden_release_gate_run(**_kwargs: Any) -> dict[str, Any]:
        raise AssertionError("release_gate must consume latest_run_dir instead of running again")

    monkeypatch.setattr("rvr_v3.runner.run", counted_run)
    monkeypatch.setattr("rvr_v3.release_gate.run", forbidden_release_gate_run)

    result = author(
        automation_root=root,
        goal="Focus username",
        locators=locators.relative_to(root),
        runtime_config=runtime.relative_to(root),
        fixture=fixture.relative_to(root),
        output_dir=output_dir.relative_to(root),
        subagent_io=subagent,
    )

    assert len(calls) == 1
    assert calls[0]["output_dir"] == (output_dir / "reviewed-run").relative_to(root)
    assert result["reviewedRunResultPath"] == str(output_dir / "reviewed-run" / "result.json")
    release_result = read_json(output_dir / "release" / "release-gate-result.json")
    assert release_result["runId"] == read_json(output_dir / "reviewed-run" / "result.json")["runId"]


class DiagnosingSubAgentIO(SubAgentIO):
    def __init__(
        self,
        *,
        scenario_responses: list[dict[str, Any]],
        failure_response: dict[str, Any] | None = None,
        safety_status: str = "passed",
        safety_blocking_findings: list[dict[str, Any]] | None = None,
    ) -> None:
        self._scenario_responses = list(scenario_responses)
        self._failure_response = failure_response if failure_response is not None else diagnosis_report()
        self._safety_status = safety_status
        self._safety_blocking_findings = safety_blocking_findings
        self.requests: list[dict[str, object]] = []

    def request(self, role: str, prompt: dict[str, object]) -> dict[str, object]:
        self.requests.append({"role": role, "prompt": prompt})
        if role == "scenario-explorer":
            if not self._scenario_responses:
                raise AssertionError("scenario-explorer script exhausted")
            return self._scenario_responses.pop(0)
        if role == "safety-reviewer":
            return safety_report_for(
                Path(str(prompt["scenarioPath"])),
                Path(str(prompt["locatorPath"])),
                Path(str(prompt["tracePath"])),
                status=self._safety_status,
                blocking_findings=self._safety_blocking_findings,
            )
        if role == "failure-diagnoser":
            return self._failure_response
        raise AssertionError(f"Unexpected role: {role}")


def failure_context(*, failed_command: str = "run") -> dict[str, Any]:
    return {
        "failedCommand": failed_command,
        "error": "Run failed",
        "evidencePaths": ["sanitized/state.json", "restricted/run.log"],
    }


def diagnosis_report(
    *,
    recommended_command: str | None = None,
    category: str = "environment",
    summary: str = "Fixture state did not satisfy the reviewed scenario.",
    safe_to_rerun: bool = True,
) -> dict[str, Any]:
    report: dict[str, Any] = {
        "status": "diagnosed",
        "category": category,
        "confidence": 0.82,
        "summary": summary,
        "evidence": ["sanitized/state.json"],
        "recommendedActions": [
            {
                "owner": "scenario-author",
                "action": "Collect a fresh redacted observation before retrying.",
            }
        ],
        "safeToRerun": safe_to_rerun,
    }
    if recommended_command is not None:
        report["recommendedCommand"] = recommended_command
    return report


def arrange_author_root(tmp_path: Path) -> tuple[Path, Path, Path, Path, Path]:
    root = tmp_path / "automation"
    locators = write_yaml(root / "locators.yaml", locators_payload())
    runtime = write_yaml(root / "runtime.yaml", runtime_payload())
    fixture = write_json(root / "fixture.json", fixture_payload())
    output_dir = root / "build" / "rvr-v3"
    return root, locators, runtime, fixture, output_dir


def locators_payload() -> dict[str, Any]:
    return {
        "apiVersion": API_VERSION,
        "kind": "LocatorSet",
        "metadata": {"app": "fixture-app"},
        "locators": {
            "login.username": {
                "bridge": {
                    "testId": "login.username",
                    "page": "page.login",
                    "role": "input",
                    "sensitive": False,
                    "review": {
                        "state": "reviewed",
                        "reviewer": "test",
                        "reviewStamp": {
                            "reviewedAt": "2026-07-06T00:00:00Z",
                            "hash": "locator-hash",
                        },
                    },
                }
            }
        },
    }


def runtime_payload() -> dict[str, Any]:
    return {
        "apiVersion": API_VERSION,
        "kind": "RuntimeConfig",
        "metadata": {"env": "test"},
        "evidence": {"mode": "redacted-summary"},
        "secrets": {"API_TOKEN": {"key": "raw-runtime-secret"}},
    }


def fixture_payload() -> dict[str, Any]:
    return {
        "apiVersion": API_VERSION,
        "state": {
            "appId": "fixture-app",
            "bridgeSessionId": "fixture-session",
            "currentPage": "page.login",
            "token": "raw-fixture-token",
        },
        "tree": {
            "page": "page.login",
            "elements": [
                {
                    "testId": "login.username",
                    "role": "input",
                    "name": "Username",
                    "page": "page.login",
                    "visible": True,
                    "enabled": True,
                    "bounds": {"x": 10, "y": 20, "width": 200, "height": 30},
                    "onFocus": {
                        "state": {"focusedTarget": "login.username"},
                        "properties": {"focused": True},
                    },
                }
            ],
        },
    }


def next_focus_payload() -> dict[str, Any]:
    return {
        "status": "next-action",
        "action": "focus",
        "target": "login.username",
        "reason": "Focus the visible username input.",
        "postcondition": {
            "target": "login.username",
            "property": "focused",
            "equals": True,
        },
    }


def complete_payload() -> dict[str, Any]:
    return {"status": "complete", "reason": "The goal is satisfied."}


def safety_report_for(
    scenario: Path,
    locators: Path,
    trace: Path,
    *,
    status: str = "passed",
    blocking_findings: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    scenario_doc = read_yaml(scenario)
    locator_doc = read_yaml(locators)
    return {
        "apiVersion": API_VERSION,
        "kind": "SafetyReviewReport",
        "status": status,
        "reviewer": "safety-reviewer",
        "traceHash": file_hash(trace),
        "scenarioHash": _canonical_digest(_scenario_hash_payload(scenario_doc)),
        "locatorHash": _canonical_digest(locator_doc),
        "blockingFindings": blocking_findings if blocking_findings is not None else [],
        "nonBlockingFindings": [],
    }


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, payload: dict[str, Any]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return path


def read_yaml(path: Path) -> dict[str, Any]:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def write_yaml(path: Path, payload: dict[str, Any]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(payload, sort_keys=False), encoding="utf-8")
    return path


def file_hash(path: Path) -> str:
    return f"sha256:{hashlib.sha256(path.read_bytes()).hexdigest()}"
