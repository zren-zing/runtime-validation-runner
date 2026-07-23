from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest
import yaml

from rvr_v3.cli import main
from rvr_v3.review import _canonical_digest, _scenario_hash_payload
from rvr_v3.subagent_workflow import InMemorySubAgentIO, WorkflowError, author


API_VERSION = "runtime-validation-runner-v3/v1"
ROOT = Path(__file__).resolve().parents[1]


def test_author_e2e_from_natural_language_to_generated_artifacts(tmp_path: Path) -> None:
    root, locators, runtime, fixture, output_dir = arrange_root(tmp_path)
    subagent = AutoSafetySubAgentIO([next_focus_payload(), complete_payload()])

    result = author(
        automation_root=root,
        goal="Focus username",
        locators=locators.relative_to(root),
        runtime_config=runtime.relative_to(root),
        fixture=fixture.relative_to(root),
        output_dir=output_dir.relative_to(root),
        generated_output_dir="generated",
        subagent_io=subagent,
    )

    trace = read_json(Path(result["tracePath"]))
    generated_scenario = read_yaml(output_dir / "generated" / "generated-scenario.yaml")
    generated_locators = read_yaml(output_dir / "generated" / "generated-locators.yaml")
    reviewed_scenario = read_yaml(Path(result["reviewedScenarioPath"]))
    release = read_json(output_dir / "release" / "release-gate-result.json")

    assert [request["role"] for request in subagent.requests] == [
        "scenario-explorer",
        "scenario-explorer",
        "safety-reviewer",
    ]
    assert [entry["action"] for entry in trace["entries"]] == ["observe", "focus", "observe"]
    assert generated_scenario["metadata"]["review"]["state"] == "generated"
    assert generated_locators["locators"]["login.username"]["bridge"]["review"]["state"] == "generated"
    assert reviewed_scenario["metadata"]["review"]["state"] == "reviewed"
    assert reviewed_scenario["metadata"]["releaseReady"] is False
    assert release["executionStatus"] == "passed"
    assert release["releaseReady"] is False
    assert Path(result["safetyReportPath"]).is_file()
    assert Path(result["proofPath"]).is_file()
    assert Path(result["reviewedRunResultPath"]).is_file()


@pytest.mark.parametrize(
    ("action", "role", "transition", "delta"),
    (
        ("rightClick", "button", "onRightClick", None),
        ("doubleClick", "button", "onDoubleClick", None),
        ("drag", "slider", "onDrag", (120, -4.5)),
    ),
)
def test_author_e2e_solidifies_extended_pointer_actions(
    tmp_path: Path,
    action: str,
    role: str,
    transition: str,
    delta: tuple[int | float, int | float] | None,
) -> None:
    root = tmp_path / "automation"
    locators_payload_value = locators_payload()
    locators_payload_value["locators"]["history.record"] = {
        "bridge": {
            "testId": "history.record",
            "page": "page.login",
            "role": role,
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
    fixture_payload_value = fixture_payload()
    fixture_payload_value["tree"]["elements"] = [
        {
            "testId": "history.record",
            "role": role,
            "name": "History record",
            "page": "page.login",
            "visible": True,
            "enabled": True,
            "checked": False,
            "bounds": {"x": 10, "y": 20, "width": 200, "height": 30},
            transition: {"properties": {"checked": True}},
        }
    ]
    locators = write_yaml(root / "locators.yaml", locators_payload_value)
    runtime = write_yaml(root / "runtime.yaml", runtime_payload())
    fixture = write_json(root / "fixture.json", fixture_payload_value)
    output_dir = root / "build" / "rvr-v3"
    next_action: dict[str, object] = {
        "status": "next-action",
        "action": action,
        "target": "history.record",
        "reason": "Exercise the selected history record action.",
        "postcondition": {
            "target": "history.record",
            "property": "checked",
            "equals": True,
        },
    }
    if delta is not None:
        next_action["deltaX"], next_action["deltaY"] = delta
    subagent = AutoSafetySubAgentIO([next_action, complete_payload()])

    result = author(
        automation_root=root,
        goal=f"Exercise {action}",
        locators=locators.relative_to(root),
        runtime_config=runtime.relative_to(root),
        fixture=fixture.relative_to(root),
        output_dir=output_dir.relative_to(root),
        generated_output_dir="generated",
        subagent_io=subagent,
    )

    generated_step = read_yaml(Path(result["scenarioPath"]))["steps"][0]
    reviewed_step = read_yaml(Path(result["reviewedScenarioPath"]))["steps"][0]
    reviewed_run_root = output_dir / "reviewed-run"
    reviewed_run_dir = next(path for path in reviewed_run_root.iterdir() if path.is_dir())
    reviewed_trace_entry = read_json(reviewed_run_dir / "trace.json")["entries"][0]

    assert generated_step["action"] == action
    assert reviewed_step["action"] == action
    assert reviewed_trace_entry["action"] == action
    if delta is not None:
        assert generated_step["deltaX"] == delta[0]
        assert generated_step["deltaY"] == delta[1]
        assert reviewed_trace_entry["deltaX"] == delta[0]
        assert reviewed_trace_entry["deltaY"] == delta[1]


def test_skill_runtime_adapter_contract_is_documented() -> None:
    skill = (ROOT / "SKILL.md").read_text(encoding="utf-8")
    command = (
        'python scripts/rvr_v3.py author --automation-root <root> --goal "<goal>" '
        "--locators <locators> --runtime-config <runtime-config> "
        "--fixture <fixture> --output-dir build/rvr-v3 "
        "--generated-output-dir generated --subagent-script <subagent-script.jsonl>"
    )

    assert command in skill
    assert "skill runtime adapter may omit this CLI fixture adapter parameter" in skill
    assert "bare CLI/CI uses --subagent-script" in skill
    assert "Skill runtime adapter contract" in skill
    assert "scenario-explorer" in skill
    assert "safety-reviewer" in skill
    assert "failure-diagnoser" in skill
    assert skill.index(command) < skill.index("Manual validate/observe/act/export/review/run")


def test_author_e2e_promotes_only_after_safety_and_uniqueness(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root, locators, runtime, fixture, output_dir = arrange_root(tmp_path)
    subagent = RecordingSafetySubAgentIO([next_focus_payload(), complete_payload()])
    from rvr_v3.subagent_workflow import prove_locators as real_prove_locators

    def recording_prove_locators(**kwargs: object) -> dict[str, object]:
        scenario_path = root / Path(str(kwargs["scenario"]))
        scenario = read_yaml(scenario_path)
        subagent.seen_during_proof = {
            "generated": scenario["metadata"]["review"]["state"],
            "reviewed_exists": (output_dir / "reviewed" / "reviewed-scenario.yaml").exists(),
        }
        return real_prove_locators(**kwargs)

    monkeypatch.setattr("rvr_v3.subagent_workflow.prove_locators", recording_prove_locators)

    author(
        automation_root=root,
        goal="Focus username",
        locators=locators.relative_to(root),
        runtime_config=runtime.relative_to(root),
        fixture=fixture.relative_to(root),
        output_dir=output_dir.relative_to(root),
        generated_output_dir="generated",
        subagent_io=subagent,
    )

    assert subagent.seen_during_safety["generated"] == "generated"
    assert subagent.seen_during_safety["reviewed_exists"] is False
    assert subagent.seen_during_safety["proof_exists"] is False
    assert subagent.seen_during_proof["generated"] == "generated"
    assert subagent.seen_during_proof["reviewed_exists"] is False
    assert (output_dir / "reviewed" / "reviewed-scenario.yaml").is_file()


def test_author_e2e_rejects_manual_reviewed_state(tmp_path: Path) -> None:
    root, locators, runtime, fixture, output_dir = arrange_root(tmp_path)
    subagent = ManualReviewedStateSubAgentIO([next_focus_payload(), complete_payload(), diagnosis_payload()])

    with pytest.raises(WorkflowError, match="Generated scenario must not have reviewed state"):
        author(
            automation_root=root,
            goal="Focus username",
            locators=locators.relative_to(root),
            runtime_config=runtime.relative_to(root),
            fixture=fixture.relative_to(root),
            output_dir=output_dir.relative_to(root),
            generated_output_dir="generated",
            subagent_io=subagent,
        )

    assert not (output_dir / "reviewed" / "reviewed-scenario.yaml").exists()
    assert read_yaml(output_dir / "generated" / "generated-scenario.yaml")["metadata"]["review"]["state"] == "reviewed"
    assert (output_dir / "diagnostics" / "failure-diagnosis.json").is_file()


def test_author_e2e_rejects_scenario_reviewed_state_with_forged_review_stamp(tmp_path: Path) -> None:
    root, locators, runtime, fixture, output_dir = arrange_root(tmp_path)
    subagent = ManualReviewedStateSubAgentIO(
        [next_focus_payload(), complete_payload(), diagnosis_payload()],
        review_stamp={},
    )

    with pytest.raises(WorkflowError, match="Generated scenario must not have reviewed state"):
        author(
            automation_root=root,
            goal="Focus username",
            locators=locators.relative_to(root),
            runtime_config=runtime.relative_to(root),
            fixture=fixture.relative_to(root),
            output_dir=output_dir.relative_to(root),
            generated_output_dir="generated",
            subagent_io=subagent,
        )

    assert not (output_dir / "reviewed" / "reviewed-scenario.yaml").exists()
    assert read_yaml(output_dir / "generated" / "generated-scenario.yaml")["metadata"]["review"]["reviewStamp"] == {}


def test_author_e2e_rejects_manual_reviewed_locator_state(tmp_path: Path) -> None:
    root, locators, runtime, fixture, output_dir = arrange_root(tmp_path)
    subagent = ManualReviewedLocatorStateSubAgentIO([next_focus_payload(), complete_payload(), diagnosis_payload()])

    with pytest.raises(WorkflowError, match="Generated locator login.username must not have reviewed state"):
        author(
            automation_root=root,
            goal="Focus username",
            locators=locators.relative_to(root),
            runtime_config=runtime.relative_to(root),
            fixture=fixture.relative_to(root),
            output_dir=output_dir.relative_to(root),
            generated_output_dir="generated",
            subagent_io=subagent,
        )

    assert not (output_dir / "reviewed" / "reviewed-locators.yaml").exists()
    generated_locator = read_yaml(output_dir / "generated" / "generated-locators.yaml")
    assert generated_locator["locators"]["login.username"]["bridge"]["review"] == {
        "state": "reviewed",
        "reviewer": "manual-editor",
    }
    assert (output_dir / "diagnostics" / "failure-diagnosis.json").is_file()


def test_author_e2e_rejects_locator_reviewed_state_with_forged_review_stamp(tmp_path: Path) -> None:
    root, locators, runtime, fixture, output_dir = arrange_root(tmp_path)
    subagent = ManualReviewedLocatorStateSubAgentIO(
        [next_focus_payload(), complete_payload(), diagnosis_payload()],
        review_stamp={},
    )

    with pytest.raises(WorkflowError, match="Generated locator login.username must not have reviewed state"):
        author(
            automation_root=root,
            goal="Focus username",
            locators=locators.relative_to(root),
            runtime_config=runtime.relative_to(root),
            fixture=fixture.relative_to(root),
            output_dir=output_dir.relative_to(root),
            generated_output_dir="generated",
            subagent_io=subagent,
        )

    assert not (output_dir / "reviewed" / "reviewed-locators.yaml").exists()
    locator_review = read_yaml(output_dir / "generated" / "generated-locators.yaml")["locators"]["login.username"][
        "bridge"
    ]["review"]
    assert locator_review["reviewStamp"] == {}


def test_author_e2e_generated_artifacts_are_initially_generated(tmp_path: Path) -> None:
    root, locators, runtime, fixture, output_dir = arrange_root(tmp_path)

    result = author(
        automation_root=root,
        goal="Focus username",
        locators=locators.relative_to(root),
        runtime_config=runtime.relative_to(root),
        fixture=fixture.relative_to(root),
        output_dir=output_dir.relative_to(root),
        generated_output_dir="generated",
        subagent_io=AutoSafetySubAgentIO([next_focus_payload(), complete_payload()]),
    )

    generated_scenario = read_yaml(Path(result["scenarioPath"]))
    generated_locators = read_yaml(Path(result["locatorPath"]))
    assert generated_scenario["metadata"]["review"] == {"state": "generated", "reviewer": "generator"}
    assert "reviewStamp" not in generated_scenario["metadata"]["review"]
    assert generated_locators["locators"]["login.username"]["bridge"]["review"] == {
        "state": "generated",
        "reviewer": "generator",
    }


def test_author_e2e_reviewed_fixture_result_is_not_release_ready(tmp_path: Path) -> None:
    root, locators, runtime, fixture, output_dir = arrange_root(tmp_path)

    result = author(
        automation_root=root,
        goal="Focus username",
        locators=locators.relative_to(root),
        runtime_config=runtime.relative_to(root),
        fixture=fixture.relative_to(root),
        output_dir=output_dir.relative_to(root),
        generated_output_dir="generated",
        subagent_io=AutoSafetySubAgentIO([next_focus_payload(), complete_payload()]),
    )

    reviewed_run = read_json(Path(result["reviewedRunResultPath"]))
    release = read_json(output_dir / "release" / "release-gate-result.json")
    assert reviewed_run["proofMode"] == "fixture"
    assert reviewed_run["executionStatus"] == "passed"
    assert reviewed_run["releaseReady"] is False
    assert release["proofMode"] == "fixture"
    assert release["releaseReady"] is False


def test_author_e2e_uses_configured_generated_output_dir(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    root, locators, runtime, fixture, output_dir = arrange_root(tmp_path)
    script = root / "subagents.jsonl"
    script.write_text(
        "\n".join(
            json.dumps(payload, sort_keys=True)
            for payload in [
                next_focus_payload(),
                complete_payload(),
                placeholder_safety_payload(),
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    status = main(
        [
            "author",
            "--automation-root",
            str(root),
            "--goal",
            "Focus username",
            "--locators",
            str(locators.relative_to(root)),
            "--runtime-config",
            str(runtime.relative_to(root)),
            "--fixture",
            str(fixture.relative_to(root)),
            "--output-dir",
            str(output_dir.relative_to(root)),
            "--generated-output-dir",
            "drafts/authoring",
            "--subagent-script",
            str(script.relative_to(root)),
            "--json",
        ]
    )

    captured = capsys.readouterr()
    payload = json.loads(captured.out)
    assert status == 0
    assert payload["ok"] is True
    assert Path(payload["scenarioPath"]) == output_dir / "drafts" / "authoring" / "generated-scenario.yaml"
    assert (output_dir / "drafts" / "authoring" / "generated-locators.yaml").is_file()
    assert not (output_dir / "generated" / "generated-scenario.yaml").exists()


@pytest.mark.parametrize("generated_output_dir", ["../escape", None])
def test_author_e2e_rejects_generated_output_dir_outside_output_dir(
    tmp_path: Path,
    generated_output_dir: str | None,
) -> None:
    root, locators, runtime, fixture, output_dir = arrange_root(tmp_path)
    requested = generated_output_dir if generated_output_dir is not None else str((tmp_path / "outside").resolve())

    with pytest.raises(WorkflowError, match="generated output dir must stay under output dir"):
        author(
            automation_root=root,
            goal="Focus username",
            locators=locators.relative_to(root),
            runtime_config=runtime.relative_to(root),
            fixture=fixture.relative_to(root),
            output_dir=output_dir.relative_to(root),
            generated_output_dir=requested,
            subagent_io=AutoSafetySubAgentIO([next_focus_payload(), complete_payload()]),
        )

    assert not output_dir.exists()


def test_author_e2e_allows_absolute_generated_output_dir_inside_output_dir(tmp_path: Path) -> None:
    root, locators, runtime, fixture, output_dir = arrange_root(tmp_path)
    generated_dir = output_dir / "absolute-generated"

    result = author(
        automation_root=root,
        goal="Focus username",
        locators=locators.relative_to(root),
        runtime_config=runtime.relative_to(root),
        fixture=fixture.relative_to(root),
        output_dir=output_dir.relative_to(root),
        generated_output_dir=generated_dir,
        subagent_io=AutoSafetySubAgentIO([next_focus_payload(), complete_payload()]),
    )

    assert Path(result["scenarioPath"]) == generated_dir / "generated-scenario.yaml"
    assert (generated_dir / "generated-locators.yaml").is_file()


class AutoSafetySubAgentIO(InMemorySubAgentIO):
    def request(self, role: str, prompt: dict[str, object]) -> dict[str, object]:
        if role != "safety-reviewer":
            return super().request(role, prompt)
        self.requests.append({"role": role, "prompt": prompt})
        return safety_report_for(
            Path(str(prompt["scenarioPath"])),
            Path(str(prompt["locatorPath"])),
            Path(str(prompt["tracePath"])),
        )


class RecordingSafetySubAgentIO(AutoSafetySubAgentIO):
    def __init__(self, responses: list[dict[str, object]]):
        super().__init__(responses)
        self.seen_during_safety: dict[str, object] = {}
        self.seen_during_proof: dict[str, object] = {}

    def request(self, role: str, prompt: dict[str, object]) -> dict[str, object]:
        if role == "safety-reviewer":
            output_dir = Path(str(prompt["outputDir"])).parent
            scenario = read_yaml(Path(str(prompt["scenarioPath"])))
            self.seen_during_safety = {
                "generated": scenario["metadata"]["review"]["state"],
                "reviewed_exists": (output_dir / "reviewed" / "reviewed-scenario.yaml").exists(),
                "proof_exists": (output_dir / "review" / "uniqueness-proof.json").exists(),
            }
        return super().request(role, prompt)


class ManualReviewedStateSubAgentIO(AutoSafetySubAgentIO):
    def __init__(self, responses: list[dict[str, object]], *, review_stamp: dict[str, object] | None = None):
        super().__init__(responses)
        self.review_stamp = review_stamp

    def request(self, role: str, prompt: dict[str, object]) -> dict[str, object]:
        if role == "safety-reviewer":
            scenario_path = Path(str(prompt["scenarioPath"]))
            scenario = read_yaml(scenario_path)
            scenario["metadata"]["review"] = {"state": "reviewed", "reviewer": "manual-editor"}
            if self.review_stamp is not None:
                scenario["metadata"]["review"]["reviewStamp"] = self.review_stamp
            write_yaml(scenario_path, scenario)
        return super().request(role, prompt)


class ManualReviewedLocatorStateSubAgentIO(AutoSafetySubAgentIO):
    def __init__(self, responses: list[dict[str, object]], *, review_stamp: dict[str, object] | None = None):
        super().__init__(responses)
        self.review_stamp = review_stamp

    def request(self, role: str, prompt: dict[str, object]) -> dict[str, object]:
        if role == "safety-reviewer":
            locator_path = Path(str(prompt["locatorPath"]))
            locator_doc = read_yaml(locator_path)
            locator_doc["locators"]["login.username"]["bridge"]["review"] = {
                "state": "reviewed",
                "reviewer": "manual-editor",
            }
            if self.review_stamp is not None:
                locator_doc["locators"]["login.username"]["bridge"]["review"]["reviewStamp"] = self.review_stamp
            write_yaml(locator_path, locator_doc)
        return super().request(role, prompt)


def arrange_root(tmp_path: Path) -> tuple[Path, Path, Path, Path, Path]:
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
        "secrets": {"API_TOKEN": {"key": "raw-runtime-key"}},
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


def placeholder_safety_payload() -> dict[str, Any]:
    return {
        "apiVersion": API_VERSION,
        "kind": "SafetyReviewReport",
        "status": "passed",
        "reviewer": "safety-reviewer",
        "traceHash": "__RVR_V3_TRACE_HASH__",
        "scenarioHash": "__RVR_V3_SCENARIO_HASH__",
        "locatorHash": "__RVR_V3_LOCATOR_HASH__",
        "blockingFindings": [],
        "nonBlockingFindings": [],
    }


def diagnosis_payload() -> dict[str, Any]:
    return {
        "status": "diagnosed",
        "category": "review-gate",
        "confidence": 0.9,
        "summary": "Manual review state was written before the review command.",
        "evidence": ["generated artifacts"],
        "recommendedActions": ["Remove reviewed state and rerun author review gates."],
        "recommendedCommand": "validate",
        "safeToRerun": False,
    }


def safety_report_for(scenario: Path, locators: Path, trace: Path) -> dict[str, Any]:
    scenario_doc = read_yaml(scenario)
    locator_doc = read_yaml(locators)
    return {
        "apiVersion": API_VERSION,
        "kind": "SafetyReviewReport",
        "status": "passed",
        "reviewer": "safety-reviewer",
        "traceHash": file_hash(trace),
        "scenarioHash": _canonical_digest(_scenario_hash_payload(scenario_doc)),
        "locatorHash": _canonical_digest(locator_doc),
        "blockingFindings": [],
        "nonBlockingFindings": [],
    }


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def read_yaml(path: Path) -> dict[str, Any]:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def write_json(path: Path, payload: dict[str, Any]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return path


def write_yaml(path: Path, payload: dict[str, Any]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(payload, sort_keys=True), encoding="utf-8")
    return path


def file_hash(path: Path) -> str:
    return f"sha256:{hashlib.sha256(path.read_bytes()).hexdigest()}"
