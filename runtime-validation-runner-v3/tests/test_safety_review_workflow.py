from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest
import yaml

from rvr_v3.cli import main
from rvr_v3.review import _canonical_digest, _scenario_hash_payload
from rvr_v3.safety_review import SafetyReviewError, write_safety_review_report
from rvr_v3.subagent_contracts import ContractError
from rvr_v3.subagent_workflow import InMemorySubAgentIO, SubAgentIO, WorkflowError, author


API_VERSION = "runtime-validation-runner-v3/v1"


def test_safety_review_validates_subagent_report_before_write(tmp_path: Path) -> None:
    root, scenario, locators, trace, output_dir = arrange_root(tmp_path)

    with pytest.raises(ContractError, match="apiVersion"):
        write_safety_review_report(
            automation_root=root,
            scenario=scenario.relative_to(root),
            locators=locators.relative_to(root),
            trace=trace.relative_to(root),
            subagent_report={"status": "passed"},
            output_dir=output_dir.relative_to(root),
        )

    assert not (output_dir / "safety-review-report.json").exists()


def test_safety_review_writes_report_artifact(tmp_path: Path) -> None:
    root, scenario, locators, trace, output_dir = arrange_root(tmp_path)
    report = safety_report_for(scenario, locators, trace)

    result = write_safety_review_report(
        automation_root=root,
        scenario=scenario.relative_to(root),
        locators=locators.relative_to(root),
        trace=trace.relative_to(root),
        subagent_report=report,
        output_dir=output_dir.relative_to(root),
    )

    report_path = output_dir / "safety-review-report.json"
    assert result == {"reportPath": str(report_path), "status": "passed"}
    assert read_json(report_path) == report


def test_safety_review_rejects_hash_mismatch(tmp_path: Path) -> None:
    root, scenario, locators, trace, output_dir = arrange_root(tmp_path)
    report = safety_report_for(scenario, locators, trace)
    report["traceHash"] = "sha256:" + ("0" * 64)

    with pytest.raises(SafetyReviewError, match="traceHash"):
        write_safety_review_report(
            automation_root=root,
            scenario=scenario.relative_to(root),
            locators=locators.relative_to(root),
            trace=trace.relative_to(root),
            subagent_report=report,
            output_dir=output_dir.relative_to(root),
        )

    assert not (output_dir / "safety-review-report.json").exists()


def test_safety_review_failed_report_blocks_review(tmp_path: Path) -> None:
    root, scenario, locators, trace, output_dir = arrange_root(tmp_path)
    report = safety_report_for(
        scenario,
        locators,
        trace,
        status="failed",
        blocking_findings=[{"severity": "high", "message": "Missing cleanup proof."}],
    )

    result = write_safety_review_report(
        automation_root=root,
        scenario=scenario.relative_to(root),
        locators=locators.relative_to(root),
        trace=trace.relative_to(root),
        subagent_report=report,
        output_dir=output_dir.relative_to(root),
    )

    report_path = output_dir / "safety-review-report.json"
    assert result == {"reportPath": str(report_path), "status": "failed"}
    assert read_json(report_path)["status"] == "failed"

    author_root, _locators, _runtime, _fixture, _author_output = arrange_author_root(tmp_path)
    safety_io = DynamicSafetySubAgentIO(
        status="failed",
        blocking_findings=[{"severity": "high", "message": "Missing cleanup proof."}],
    )
    with pytest.raises(WorkflowError, match="safety-reviewer report has blocking findings"):
        run_author(author_root, safety_io)

    review_dir = author_root / "build" / "rvr-v3" / "review"
    failure = read_json(review_dir / "safety-review-failure.json")
    assert failure["kind"] == "SafetyReviewFailure"
    assert failure["failedCommand"] == "safety-review"
    assert failure["reportPath"].endswith("safety-review-report.json")
    assert not (review_dir / "uniqueness-proof.json").exists()


def test_author_runs_safety_review_after_export(tmp_path: Path) -> None:
    root, locators, runtime, fixture, output_dir = arrange_author_root(tmp_path)
    subagent = DynamicSafetySubAgentIO()

    result = author(
        automation_root=root,
        goal="Focus username",
        locators=locators.relative_to(root),
        runtime_config=runtime.relative_to(root),
        fixture=fixture.relative_to(root),
        output_dir=output_dir.relative_to(root),
        subagent_io=subagent,
    )

    assert [request["role"] for request in subagent.requests] == [
        "scenario-explorer",
        "scenario-explorer",
        "safety-reviewer",
    ]
    safety_prompt = subagent.requests[-1]["prompt"]
    assert Path(safety_prompt["scenarioPath"]).name == "generated-scenario.yaml"
    assert Path(safety_prompt["locatorPath"]).name == "generated-locators.yaml"
    assert Path(safety_prompt["tracePath"]).name == "trace.json"
    assert safety_prompt["goal"] == "Focus username"
    assert safety_prompt["intendedEnvironment"] == {
        "proofMode": "fixture",
        "runtimeMetadata": {"env": "test"},
        "evidenceMode": "redacted-summary",
    }
    assert safety_prompt["scenario"]["kind"] == "Scenario"
    assert safety_prompt["scenario"]["steps"][0]["target"] == "login.username"
    assert safety_prompt["locators"]["kind"] == "LocatorSet"
    assert safety_prompt["locators"]["locators"]["login.username"]["bridge"]["testId"] == "login.username"
    assert safety_prompt["traceSummary"] == {
        "status": "passed",
        "proofMode": "fixture",
        "entryCount": 3,
        "actions": [
            {"action": "observe"},
            {"action": "focus", "target": "login.username"},
            {"action": "observe"},
        ],
    }
    assert safety_prompt["hashes"]["traceHash"] == safety_prompt["traceHash"]
    assert safety_prompt["hashes"]["scenarioHash"] == safety_report_for(
        Path(str(safety_prompt["scenarioPath"])),
        Path(str(safety_prompt["locatorPath"])),
        Path(str(safety_prompt["tracePath"])),
    )["scenarioHash"]
    assert safety_prompt["manifest"]["kind"] == "ExportManifest"
    assert safety_prompt["manifest"]["evidenceReferences"] == [
        {
            "path": "sanitized/state.json",
            "hash": safety_prompt["manifest"]["evidenceReferences"][0]["hash"],
            "restricted": False,
        },
        {
            "path": "sanitized/workflow-transcript.json",
            "hash": safety_prompt["manifest"]["evidenceReferences"][1]["hash"],
            "restricted": False,
        },
    ]
    assert safety_prompt["evidence"] == {
        "manifestPath": safety_prompt["manifestPath"],
        "references": safety_prompt["manifest"]["evidenceReferences"],
    }
    assert safety_prompt["runtimeConfig"] == {
        "apiVersion": API_VERSION,
        "kind": "RuntimeConfig",
        "metadata": {"env": "test"},
        "evidence": {"mode": "redacted-summary"},
        "secrets": {"API_TOKEN": {"name": "API_TOKEN"}},
    }
    prompt_text = json.dumps(safety_prompt, sort_keys=True)
    assert "raw-runtime-secret" not in prompt_text
    assert "restricted/" not in prompt_text
    assert result["safetyReportPath"].endswith("safety-review-report.json")
    assert result["proofPath"].endswith("uniqueness-proof.json")
    assert (output_dir / "review" / "safety-review-report.json").is_file()
    assert (output_dir / "review" / "uniqueness-proof.json").is_file()


def test_safety_review_cli_writes_report_artifact(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root, scenario, locators, trace, output_dir = arrange_root(tmp_path)
    subagent_report = write_json(root / "subagent-safety-report.json", safety_report_for(scenario, locators, trace))

    status = main(
        [
            "safety-review",
            "--automation-root",
            str(root),
            "--scenario",
            str(scenario.relative_to(root)),
            "--locators",
            str(locators.relative_to(root)),
            "--trace",
            str(trace.relative_to(root)),
            "--subagent-report",
            str(subagent_report.relative_to(root)),
            "--output-dir",
            str(output_dir.relative_to(root)),
            "--json",
        ]
    )

    payload = json.loads(capsys.readouterr().out)
    assert status == 0
    assert payload["ok"] is True
    assert payload["command"] == "safety-review"
    assert Path(payload["reportPath"]).is_file()


def test_safety_review_cli_rejects_duplicate_keys(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root, scenario, locators, trace, output_dir = arrange_root(tmp_path)
    subagent_report = root / "subagent-safety-report.json"
    subagent_report.write_text(
        '{"apiVersion":"runtime-validation-runner-v3/v1","apiVersion":"runtime-validation-runner-v3/v1"}\n',
        encoding="utf-8",
    )

    status = main(
        [
            "safety-review",
            "--automation-root",
            str(root),
            "--scenario",
            str(scenario.relative_to(root)),
            "--locators",
            str(locators.relative_to(root)),
            "--trace",
            str(trace.relative_to(root)),
            "--subagent-report",
            str(subagent_report.relative_to(root)),
            "--output-dir",
            str(output_dir.relative_to(root)),
            "--json",
        ]
    )

    payload = json.loads(capsys.readouterr().out)
    assert status == 1
    assert payload["ok"] is False
    assert payload["error"] == "Duplicate key in file: subagent-safety-report.json"
    assert not (output_dir / "safety-review-report.json").exists()


def test_safety_review_cli_rejects_report_path_escape(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root, scenario, locators, trace, output_dir = arrange_root(tmp_path)

    status = main(
        [
            "safety-review",
            "--automation-root",
            str(root),
            "--scenario",
            str(scenario.relative_to(root)),
            "--locators",
            str(locators.relative_to(root)),
            "--trace",
            str(trace.relative_to(root)),
            "--subagent-report",
            "../subagent-safety-report.json",
            "--output-dir",
            str(output_dir.relative_to(root)),
            "--json",
        ]
    )

    payload = json.loads(capsys.readouterr().out)
    assert status == 2
    assert payload["ok"] is False
    assert payload["error"] == "Path escapes automation root: ../subagent-safety-report.json"


def test_author_safety_failure_artifact_rejects_duplicate_yaml_without_absolute_path(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from rvr_v3.export import export_drafts as real_export_drafts

    root, locators, runtime, fixture, output_dir = arrange_author_root(tmp_path)
    subagent = DynamicSafetySubAgentIO()

    def corrupting_export_drafts(**kwargs: Any) -> dict[str, Any]:
        result = real_export_drafts(**kwargs)
        Path(str(result["scenarioPath"])).write_text(
            "apiVersion: runtime-validation-runner-v3/v1\napiVersion: duplicate\n",
            encoding="utf-8",
        )
        return result

    monkeypatch.setattr("rvr_v3.subagent_workflow.export_drafts", corrupting_export_drafts)

    with pytest.raises(WorkflowError, match="safety-review failed"):
        author(
            automation_root=root,
            goal="Focus username",
            locators=locators.relative_to(root),
            runtime_config=runtime.relative_to(root),
            fixture=fixture.relative_to(root),
            output_dir=output_dir.relative_to(root),
            subagent_io=subagent,
        )

    failure = read_json(output_dir / "review" / "safety-review-failure.json")
    assert failure["failedCommand"] == "safety-review"
    assert failure["error"] == "Duplicate key in file: build/rvr-v3/generated/generated-scenario.yaml"
    assert str(root) not in json.dumps(failure, sort_keys=True)
    assert not (output_dir / "review" / "uniqueness-proof.json").exists()


class DynamicSafetySubAgentIO(SubAgentIO):
    def __init__(
        self,
        *,
        status: str = "passed",
        blocking_findings: list[dict[str, Any]] | None = None,
    ) -> None:
        self.requests: list[dict[str, object]] = []
        self.status = status
        self.blocking_findings = blocking_findings

    def request(self, role: str, prompt: dict[str, object]) -> dict[str, object]:
        self.requests.append({"role": role, "prompt": prompt})
        if role == "scenario-explorer" and len(self.requests) == 1:
            return next_focus_payload()
        if role == "scenario-explorer":
            return complete_payload()
        if role == "safety-reviewer":
            return safety_report_for(
                Path(str(prompt["scenarioPath"])),
                Path(str(prompt["locatorPath"])),
                Path(str(prompt["tracePath"])),
                status=self.status,
                blocking_findings=self.blocking_findings,
            )
        raise AssertionError(f"Unexpected role: {role}")


def arrange_root(tmp_path: Path) -> tuple[Path, Path, Path, Path, Path]:
    root = tmp_path / "automation"
    scenario = write_yaml(root / "generated-scenario.yaml", scenario_payload())
    locators = write_yaml(root / "generated-locators.yaml", locators_payload())
    trace = write_json(root / "trace.json", trace_payload())
    output_dir = root / "review"
    return root, scenario, locators, trace, output_dir


def arrange_author_root(tmp_path: Path) -> tuple[Path, Path, Path, Path, Path]:
    root = tmp_path / "automation"
    locators = write_yaml(root / "locators.yaml", author_locators_payload())
    runtime = write_yaml(root / "runtime.yaml", runtime_payload())
    fixture = write_json(root / "fixture.json", fixture_payload())
    output_dir = root / "build" / "rvr-v3"
    return root, locators, runtime, fixture, output_dir


def run_author(root: Path, subagent_io: SubAgentIO) -> dict[str, Any]:
    return author(
        automation_root=root,
        goal="Focus username",
        locators="locators.yaml",
        runtime_config="runtime.yaml",
        fixture="fixture.json",
        output_dir="build/rvr-v3",
        subagent_io=subagent_io,
    )


def scenario_payload() -> dict[str, Any]:
    return {
        "apiVersion": API_VERSION,
        "kind": "Scenario",
        "metadata": {
            "id": "generated:focus username",
            "review": {"state": "generated", "reviewer": "scenario-explorer"},
        },
        "defaults": {"via": "bridge"},
        "steps": [
            {
                "action": "focus",
                "target": "login.username",
                "postcondition": {
                    "target": "login.username",
                    "property": "focused",
                    "equals": True,
                },
            }
        ],
    }


def locators_payload() -> dict[str, Any]:
    return {
        "apiVersion": API_VERSION,
        "kind": "LocatorSet",
        "metadata": {"sourceScenario": "generated:focus username"},
        "locators": {
            "login.username": {
                "bridge": {
                    "testId": "login.username",
                    "role": "input",
                    "page": "page.login",
                    "sensitive": False,
                    "review": {"state": "generated", "reviewer": "scenario-explorer"},
                }
            }
        },
    }


def author_locators_payload() -> dict[str, Any]:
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
        "state": {"appId": "fixture-app", "bridgeSessionId": "fixture-session", "currentPage": "page.login"},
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


def trace_payload() -> dict[str, Any]:
    return {
        "apiVersion": API_VERSION,
        "kind": "ActionTrace",
        "runId": "run-1",
        "scenarioId": "generated:focus username",
        "status": "passed",
        "proofMode": "fixture",
        "entries": [{"action": "focus", "target": "login.username"}],
        "artifactHashes": {},
    }


def safety_report_for(
    scenario: Path,
    locators: Path,
    trace: Path,
    *,
    status: str = "passed",
    blocking_findings: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    scenario_doc = read_yaml(scenario)
    locators_doc = read_yaml(locators)
    return {
        "apiVersion": API_VERSION,
        "kind": "SafetyReviewReport",
        "status": status,
        "reviewer": "safety-reviewer",
        "traceHash": file_hash(trace),
        "scenarioHash": _canonical_digest(_scenario_hash_payload(scenario_doc)),
        "locatorHash": _canonical_digest(locators_doc),
        "blockingFindings": blocking_findings if blocking_findings is not None else [],
        "nonBlockingFindings": [],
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
