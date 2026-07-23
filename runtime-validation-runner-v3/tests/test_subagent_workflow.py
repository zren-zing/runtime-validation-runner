from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any

import pytest
import yaml

from rvr_v3.cli import COMMANDS, main
from rvr_v3.review import _canonical_digest, _scenario_hash_payload
from rvr_v3.subagent_workflow import InMemorySubAgentIO, WorkflowError, author


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, payload: dict[str, Any]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return path


def write_yaml(path: Path, payload: dict[str, Any]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(payload, sort_keys=True), encoding="utf-8")
    return path


def fixture_payload() -> dict[str, Any]:
    return {
        "apiVersion": "runtime-validation-runner-v3/v1",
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


def locators_payload() -> dict[str, Any]:
    return {
        "apiVersion": "runtime-validation-runner-v3/v1",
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
        "apiVersion": "runtime-validation-runner-v3/v1",
        "kind": "RuntimeConfig",
        "metadata": {"env": "test"},
        "evidence": {"mode": "redacted-summary"},
        "secrets": {
            "API_TOKEN": {"key": "raw-runtime-key"},
            "LOGIN_USERNAME": {"env": "RVR_TEST_LOGIN_USERNAME"},
        },
    }


def arrange_root(tmp_path: Path) -> tuple[Path, Path, Path, Path, Path]:
    root = tmp_path / "automation"
    locators = write_yaml(root / "locators.yaml", locators_payload())
    runtime = write_yaml(root / "runtime.yaml", runtime_payload())
    fixture = write_json(root / "fixture.json", fixture_payload())
    output_dir = root / "build" / "rvr-v3"
    return root, locators, runtime, fixture, output_dir


def complete_payload() -> dict[str, Any]:
    return {"status": "complete", "reason": "The goal is satisfied."}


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


def run_author(
    root: Path,
    locators: Path,
    runtime: Path,
    fixture: Path,
    output_dir: Path,
    responses: list[dict[str, Any]],
    *,
    max_iterations: int = 8,
) -> dict[str, Any]:
    return author(
        automation_root=root,
        goal="Focus username",
        locators=locators.relative_to(root),
        runtime_config=runtime.relative_to(root),
        fixture=fixture.relative_to(root),
        output_dir=output_dir.relative_to(root),
        subagent_io=AutoSafetySubAgentIO(responses),
        max_iterations=max_iterations,
    )


def run_author_with_goal(
    root: Path,
    locators: Path,
    runtime: Path,
    fixture: Path,
    output_dir: Path,
    responses: list[dict[str, Any]],
    *,
    goal: str,
) -> dict[str, Any]:
    return author(
        automation_root=root,
        goal=goal,
        locators=locators.relative_to(root),
        runtime_config=runtime.relative_to(root),
        fixture=fixture.relative_to(root),
        output_dir=output_dir.relative_to(root),
        subagent_io=AutoSafetySubAgentIO(responses),
    )


def latest_run(output_dir: Path) -> Path:
    runs = sorted(path for path in output_dir.iterdir() if path.is_dir())
    assert runs
    return runs[-1]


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


def safety_report_for(scenario: Path, locators: Path, trace: Path) -> dict[str, Any]:
    scenario_doc = yaml.safe_load(scenario.read_text(encoding="utf-8"))
    locator_doc = yaml.safe_load(locators.read_text(encoding="utf-8"))
    return {
        "apiVersion": "runtime-validation-runner-v3/v1",
        "kind": "SafetyReviewReport",
        "status": "passed",
        "reviewer": "safety-reviewer",
        "traceHash": file_hash(trace),
        "scenarioHash": _canonical_digest(_scenario_hash_payload(scenario_doc)),
        "locatorHash": _canonical_digest(locator_doc),
        "blockingFindings": [],
        "nonBlockingFindings": [],
    }


def test_author_observes_before_requesting_subagent_action(tmp_path: Path) -> None:
    root, locators, runtime, fixture, output_dir = arrange_root(tmp_path)
    subagent = AutoSafetySubAgentIO([next_focus_payload(), complete_payload()])

    author(
        automation_root=root,
        goal="Focus username",
        locators=locators.relative_to(root),
        runtime_config=runtime.relative_to(root),
        fixture=fixture.relative_to(root),
        output_dir=output_dir.relative_to(root),
        subagent_io=subagent,
    )

    prompt = subagent.requests[0]["prompt"]
    assert prompt["goal"] == "Focus username"
    assert prompt["observation"]["state"]["currentPage"] == "page.login"


def test_author_rejects_malformed_subagent_output_before_act(tmp_path: Path) -> None:
    root, locators, runtime, fixture, output_dir = arrange_root(tmp_path)

    with pytest.raises(WorkflowError, match="SubAgent output failed validation"):
        run_author(root, locators, runtime, fixture, output_dir, [{"status": "next-action", "action": "focus"}])

    assert output_dir.exists()
    assert list(output_dir.iterdir()) == []


def test_author_requires_runtime_config_before_review_path(tmp_path: Path) -> None:
    root, locators, runtime, fixture, output_dir = arrange_root(tmp_path)
    runtime.unlink()

    with pytest.raises(WorkflowError, match="Runtime config"):
        run_author(root, locators, runtime, fixture, output_dir, [complete_payload()])

    assert not output_dir.exists()


def test_author_appends_action_entries_from_runner_act_trace(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root, locators, runtime, fixture, output_dir = arrange_root(tmp_path)
    gate_trace = root / "gate-run" / "trace.json"

    def fake_act(**_kwargs: Any) -> dict[str, Any]:
        write_json(
            gate_trace,
            {
                "apiVersion": "runtime-validation-runner-v3/v1",
                "kind": "ActionTrace",
                "runId": "gate-run",
                "scenarioId": "act",
                "status": "passed",
                "proofMode": "fixture",
                "entries": [
                    {
                        "action": "focus",
                        "target": "login.username",
                        "source": "runner-act-trace",
                    }
                ],
                "artifactHashes": {},
            },
        )
        return {"runId": "gate-run", "tracePath": str(gate_trace)}

    monkeypatch.setattr("rvr_v3.runner.act", fake_act)

    result = run_author(root, locators, runtime, fixture, output_dir, [next_focus_payload(), complete_payload()])

    trace = read_json(Path(result["tracePath"]))
    assert [entry["action"] for entry in trace["entries"]] == ["observe", "focus", "observe"]
    assert trace["entries"][1] == {
        "action": "focus",
        "target": "login.username",
        "source": "runner-act-trace",
        "reason": "Focus the visible username input.",
        "postcondition": next_focus_payload()["postcondition"],
    }


def test_author_passes_value_action_options_to_runner_act(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root, locators, runtime, fixture, output_dir = arrange_root(tmp_path)
    captured: dict[str, Any] = {}
    gate_trace = root / "gate-run" / "trace.json"
    monkeypatch.setenv("RVR_TEST_LOGIN_USERNAME", "[configured]")
    payload = {
        "status": "next-action",
        "action": "type",
        "target": "login.username",
        "reason": "Type the configured username.",
        "value": {"secretRef": "LOGIN_USERNAME"},
        "postcondition": {
            "target": "login.username",
            "property": "value",
            "equals": "[configured]",
        },
    }

    def fake_act(**kwargs: Any) -> dict[str, Any]:
        captured.update(kwargs)
        write_json(
            gate_trace,
            {
                "apiVersion": "runtime-validation-runner-v3/v1",
                "kind": "ActionTrace",
                "runId": "gate-run",
                "scenarioId": "act",
                "status": "passed",
                "proofMode": "fixture",
                "entries": [
                    {
                        "action": "type",
                        "target": "login.username",
                        "value": "[REDACTED_SECRET]",
                        "secret": True,
                        "secretRef": "LOGIN_USERNAME",
                    }
                ],
                "artifactHashes": {},
            },
        )
        return {"runId": "gate-run", "tracePath": str(gate_trace)}

    monkeypatch.setattr("rvr_v3.runner.act", fake_act)

    run_author(root, locators, runtime, fixture, output_dir, [payload, complete_payload()])

    assert captured["value"] is None
    assert captured["secret_ref"] == "LOGIN_USERNAME"
    assert captured["runtime_config"] == runtime.relative_to(root)


def test_author_reobserves_after_action(tmp_path: Path) -> None:
    root, locators, runtime, fixture, output_dir = arrange_root(tmp_path)

    run_author(root, locators, runtime, fixture, output_dir, [next_focus_payload(), complete_payload()])

    trace = read_json(latest_run(output_dir) / "trace.json")
    observe_entries = [entry for entry in trace["entries"] if entry["action"] == "observe"]
    assert len(observe_entries) == 2
    assert observe_entries[-1]["state"]["focusedTarget"] == "login.username"
    assert "focused" in json.dumps(observe_entries[-1]["state"])


def test_author_exports_when_subagent_reports_complete_with_trace(tmp_path: Path) -> None:
    root, locators, runtime, fixture, output_dir = arrange_root(tmp_path)
    export_dir = output_dir / "generated"

    result = author(
        automation_root=root,
        goal="Focus username",
        locators=locators.relative_to(root),
        runtime_config=runtime.relative_to(root),
        fixture=fixture.relative_to(root),
        output_dir=output_dir.relative_to(root),
        subagent_io=AutoSafetySubAgentIO([next_focus_payload(), complete_payload()]),
        max_iterations=8,
    )

    manifest = read_json(Path(result["manifestPath"]))
    assert manifest["outputs"] == {
        "locators": "generated-locators.yaml",
        "scenario": "generated-scenario.yaml",
    }
    assert (export_dir / "generated-scenario.yaml").is_file()


def test_author_generates_uniqueness_proof_after_export(tmp_path: Path) -> None:
    root, locators, runtime, fixture, output_dir = arrange_root(tmp_path)

    result = run_author(root, locators, runtime, fixture, output_dir, [next_focus_payload(), complete_payload()])

    scenario = yaml.safe_load(Path(result["scenarioPath"]).read_text(encoding="utf-8"))
    locator_doc = yaml.safe_load(Path(result["locatorPath"]).read_text(encoding="utf-8"))
    proof_path = output_dir / "review" / "uniqueness-proof.json"
    proof = read_json(proof_path)
    assert result["proofPath"] == str(proof_path)
    assert proof["kind"] == "UniquenessProof"
    assert proof["status"] == "passed"
    assert proof["proofMode"] == "fixture"
    assert proof["scenarioHash"] == _canonical_digest(_scenario_hash_payload(scenario))
    assert proof["locatorHash"] == _canonical_digest(locator_doc)
    assert proof["fixtureHash"] == file_hash(fixture)
    assert proof["targets"] == [{"candidateCount": 1, "target": "login.username"}]


def test_author_writes_uniqueness_failure_artifact_when_proof_fails(tmp_path: Path) -> None:
    root, locators, runtime, fixture, output_dir = arrange_root(tmp_path)
    fixture_doc = fixture_payload()
    duplicate = fixture_doc["tree"]["elements"][0].copy()
    duplicate["role"] = "button"
    fixture_doc["tree"]["elements"].append(duplicate)
    write_json(fixture, fixture_doc)

    with pytest.raises(WorkflowError, match="prove-locators failed"):
        run_author(root, locators, runtime, fixture, output_dir, [next_focus_payload(), complete_payload()])

    review_dir = output_dir / "review"
    failure = read_json(review_dir / "uniqueness-failure.json")
    assert failure["kind"] == "UniquenessFailure"
    assert failure["status"] == "failed"
    assert failure["failedCommand"] == "prove-locators"
    assert failure["safeToRerun"] is True
    assert "not unique" in failure["error"]
    assert not (review_dir / "uniqueness-proof.json").exists()
    scenario = yaml.safe_load((output_dir / "generated" / "generated-scenario.yaml").read_text(encoding="utf-8"))
    locators_doc = yaml.safe_load((output_dir / "generated" / "generated-locators.yaml").read_text(encoding="utf-8"))
    assert scenario["metadata"]["review"]["state"] == "generated"
    assert locators_doc["locators"]["login.username"]["bridge"]["review"]["state"] == "generated"


def test_author_removes_stale_uniqueness_proof_when_later_proof_fails(tmp_path: Path) -> None:
    root, locators, runtime, fixture, output_dir = arrange_root(tmp_path)
    first = run_author(root, locators, runtime, fixture, output_dir, [next_focus_payload(), complete_payload()])
    proof_path = Path(first["proofPath"])
    assert proof_path.is_file()

    fixture_doc = fixture_payload()
    duplicate = fixture_doc["tree"]["elements"][0].copy()
    duplicate["role"] = "button"
    fixture_doc["tree"]["elements"].append(duplicate)
    write_json(fixture, fixture_doc)

    with pytest.raises(WorkflowError, match="prove-locators failed"):
        run_author(root, locators, runtime, fixture, output_dir, [next_focus_payload(), complete_payload()])

    assert not proof_path.exists()
    assert (output_dir / "review" / "uniqueness-failure.json").is_file()


def test_author_ignores_subagent_complete_trace_and_exports_known_trace(tmp_path: Path) -> None:
    root, locators, runtime, fixture, output_dir = arrange_root(tmp_path)
    external_trace = write_json(
        root / "external-trace.json",
        {
            "apiVersion": "runtime-validation-runner-v3/v1",
            "kind": "ActionTrace",
            "runId": "external-run",
            "scenarioId": "generated:external",
            "status": "passed",
            "proofMode": "fixture",
            "entries": [{"action": "click", "target": "external.target"}],
            "artifactHashes": {"sanitized/state.json": "sha256:external"},
        },
    )

    result = run_author(
        root,
        locators,
        runtime,
        fixture,
        output_dir,
        [
            next_focus_payload(),
            {"status": "complete", "reason": "done", "trace": str(external_trace.relative_to(root))},
        ],
    )

    manifest = read_json(Path(result["manifestPath"]))
    scenario = yaml.safe_load(Path(result["scenarioPath"]).read_text(encoding="utf-8"))
    assert manifest["scenarioId"] == "generated:Focus username"
    assert manifest["trace"] == "trace.json"
    assert scenario["metadata"]["id"] == "generated:Focus username"
    assert scenario["steps"][0]["target"] == "login.username"


def test_author_trace_is_export_compatible_generated_trace(tmp_path: Path) -> None:
    root, locators, runtime, fixture, output_dir = arrange_root(tmp_path)

    result = run_author(root, locators, runtime, fixture, output_dir, [next_focus_payload(), complete_payload()])

    trace = read_json(Path(result["tracePath"]))
    assert trace["kind"] == "ActionTrace"
    assert trace["status"] == "passed"
    assert trace["scenarioId"].startswith("generated:")
    assert "sanitized/state.json" in trace["artifactHashes"]
    assert Path(result["scenarioPath"]).is_file()


def test_author_stops_without_artifacts_when_subagent_blocks(tmp_path: Path) -> None:
    root, locators, runtime, fixture, output_dir = arrange_root(tmp_path)

    result = run_author(
        root,
        locators,
        runtime,
        fixture,
        output_dir,
        [{"status": "blocked", "reason": "The visible state is ambiguous."}],
    )

    assert result["status"] == "blocked"
    assert output_dir.exists()
    assert list(output_dir.iterdir()) == []


def test_author_preserves_preexisting_empty_output_dir_when_blocked(tmp_path: Path) -> None:
    root, locators, runtime, fixture, output_dir = arrange_root(tmp_path)
    output_dir.mkdir(parents=True)

    result = run_author(
        root,
        locators,
        runtime,
        fixture,
        output_dir,
        [{"status": "blocked", "reason": "The visible state is ambiguous."}],
    )

    assert result["status"] == "blocked"
    assert output_dir.is_dir()
    assert list(output_dir.iterdir()) == []


def test_author_enforces_max_iterations(tmp_path: Path) -> None:
    root, locators, runtime, fixture, output_dir = arrange_root(tmp_path)

    with pytest.raises(WorkflowError, match="max iterations"):
        run_author(
            root,
            locators,
            runtime,
            fixture,
            output_dir,
            [{"status": "observe-required", "reason": "Need current state.", "neededEvidence": ["state"]}],
            max_iterations=1,
        )

    assert output_dir.exists()
    assert list(output_dir.iterdir()) == []


def test_author_writes_workflow_transcript_without_raw_secrets(tmp_path: Path) -> None:
    root, locators, runtime, fixture, output_dir = arrange_root(tmp_path)

    result = run_author(root, locators, runtime, fixture, output_dir, [next_focus_payload(), complete_payload()])

    transcript_path = Path(result["transcriptPath"])
    transcript = transcript_path.read_text(encoding="utf-8")
    assert "raw-fixture-token" not in transcript
    assert "raw-runtime-key" not in transcript
    assert "[REDACTED_SECRET]" in transcript


def test_author_redacts_free_text_secrets_from_workflow_transcript(tmp_path: Path) -> None:
    root, locators, runtime, fixture, output_dir = arrange_root(tmp_path)
    response = {
        **next_focus_payload(),
        "reason": "Use token abc and password hunter2 while focusing.",
    }

    result = run_author_with_goal(
        root,
        locators,
        runtime,
        fixture,
        output_dir,
        [response, complete_payload()],
        goal="Focus username with password hunter2 and token abc",
    )

    transcript = Path(result["transcriptPath"]).read_text(encoding="utf-8")
    assert "hunter2" not in transcript
    assert "token abc" not in transcript
    assert "password hunter2" not in transcript
    assert "[REDACTED_SECRET]" in transcript


def test_author_redacts_punctuated_free_text_secrets_from_workflow_transcript(tmp_path: Path) -> None:
    root, locators, runtime, fixture, output_dir = arrange_root(tmp_path)
    response = {
        **next_focus_payload(),
        "reason": "Use token=abc and password:hunter2 and api_key=xyz.",
    }

    result = run_author_with_goal(
        root,
        locators,
        runtime,
        fixture,
        output_dir,
        [response, complete_payload()],
        goal="Focus username with token=abc password:hunter2 api_key=xyz",
    )

    transcript = Path(result["transcriptPath"]).read_text(encoding="utf-8")
    assert "token=abc" not in transcript
    assert "password:hunter2" not in transcript
    assert "api_key=xyz" not in transcript
    assert "abc" not in transcript
    assert "hunter2" not in transcript
    assert "xyz" not in transcript
    assert "[REDACTED_SECRET]" in transcript


def test_author_cli_uses_jsonl_subagent_script(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root, locators, runtime, fixture, output_dir = arrange_root(tmp_path)
    script = root / "subagent.jsonl"
    script.write_text(
        "\n".join(
            json.dumps(payload, sort_keys=True)
            for payload in [
                next_focus_payload(),
                complete_payload(),
                {
                    "apiVersion": "runtime-validation-runner-v3/v1",
                    "kind": "SafetyReviewReport",
                    "status": "passed",
                    "reviewer": "safety-reviewer",
                    "traceHash": "__RVR_V3_TRACE_HASH__",
                    "scenarioHash": "__RVR_V3_SCENARIO_HASH__",
                    "locatorHash": "__RVR_V3_LOCATOR_HASH__",
                    "blockingFindings": [],
                    "nonBlockingFindings": [],
                },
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
            "--subagent-script",
            str(script.relative_to(root)),
            "--json",
        ]
    )

    payload = json.loads(capsys.readouterr().out)
    assert status == 0
    assert payload["ok"] is True
    assert payload["command"] == "author"
    assert Path(payload["tracePath"]).is_file()


@pytest.mark.parametrize("path_mode", ["relative-escape", "absolute-outside"])
def test_author_cli_rejects_subagent_script_outside_automation_root(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    path_mode: str,
) -> None:
    root, locators, runtime, fixture, output_dir = arrange_root(tmp_path)
    outside = tmp_path / "outside.jsonl"
    outside.write_text(json.dumps(complete_payload()) + "\n", encoding="utf-8")
    script_arg = "../outside.jsonl" if path_mode == "relative-escape" else str(outside.resolve())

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
            "--subagent-script",
            script_arg,
            "--json",
        ]
    )

    payload = json.loads(capsys.readouterr().out)
    assert status == 2
    assert payload["ok"] is False
    assert "Path escapes automation root" in payload["error"]
    assert not output_dir.exists()


def test_runner_cli_doc_commands_match_cli_commands() -> None:
    root = Path(__file__).resolve().parents[1]
    docs = (root / "docs" / "runner-cli.md").read_text(encoding="utf-8")
    match = re.search(
        r"<!-- COMMANDS:START -->\s*```text\n(.*?)\n```\s*<!-- COMMANDS:END -->",
        docs,
        flags=re.DOTALL,
    )

    assert match is not None
    documented = tuple(line.strip() for line in match.group(1).splitlines() if line.strip())
    assert documented == COMMANDS


def test_runner_cli_docs_describe_author_not_explore_as_subagent_workflow() -> None:
    root = Path(__file__).resolve().parents[1]
    docs = (root / "docs" / "runner-cli.md").read_text(encoding="utf-8")
    explore_section = docs.split("## explore", 1)[1].split("## run", 1)[0]

    assert "## author" in docs
    assert "primary natural-language SubAgent workflow" in explore_section
    assert "Ask the model or SubAgent" not in explore_section
    assert "legacy one-step planner" in explore_section


def file_hash(path: Path) -> str:
    return f"sha256:{hashlib.sha256(path.read_bytes()).hexdigest()}"
