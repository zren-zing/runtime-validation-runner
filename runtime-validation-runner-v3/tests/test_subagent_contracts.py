from __future__ import annotations

import json
import re
import shlex
from pathlib import Path

import pytest

from rvr_v3.cli import build_parser
from rvr_v3.subagent_contracts import (
    ContractError,
    command_plan_from_subagent_output,
    validate_subagent_output,
)
from rvr_v3.review import _canonical_digest as canonical_digest
from rvr_v3.review import _scenario_hash_payload as scenario_hash_payload


ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "SKILL.md"
SUBAGENT_ROOT = ROOT / "references" / "subagents"


def _json_blocks(path: Path) -> list[dict[str, object]]:
    text = path.read_text(encoding="utf-8")
    blocks = re.findall(r"```json\n(.*?)\n```", text, flags=re.DOTALL)
    return [json.loads(block) for block in blocks]


def _powershell_commands(path: Path) -> list[list[str]]:
    text = path.read_text(encoding="utf-8")
    blocks = re.findall(r"```powershell\n(.*?)\n```", text, flags=re.DOTALL)
    commands: list[list[str]] = []
    for block in blocks:
        for raw_line in block.splitlines():
            line = raw_line.strip()
            if line.startswith("python scripts/rvr_v3.py "):
                commands.append(shlex.split(line, posix=False))
    return commands


def test_skill_workflow_commands_match_current_cli_options() -> None:
    parser = build_parser()

    commands = _powershell_commands(SKILL)

    assert commands
    for command in commands:
        assert command[:2] == ["python", "scripts/rvr_v3.py"]
        parser.parse_args(command[2:])


def test_subagent_json_examples_are_valid_contract_outputs() -> None:
    examples = {
        "scenario-explorer": _json_blocks(SUBAGENT_ROOT / "scenario-explorer.md"),
        "safety-reviewer": _json_blocks(SUBAGENT_ROOT / "safety-reviewer.md"),
        "failure-diagnoser": _json_blocks(SUBAGENT_ROOT / "failure-diagnoser.md"),
    }

    for role, role_examples in examples.items():
        assert role_examples
        for example in role_examples:
            validate_subagent_output(role, example)
            command_plan_from_subagent_output(role, example)


def test_scenario_explorer_defines_all_status_shapes() -> None:
    examples = _json_blocks(SUBAGENT_ROOT / "scenario-explorer.md")
    statuses = {example["status"] for example in examples}

    assert statuses == {"next-action", "observe-required", "complete", "blocked"}


def test_failure_diagnoser_defines_all_status_shapes() -> None:
    examples = _json_blocks(SUBAGENT_ROOT / "failure-diagnoser.md")
    statuses = {example["status"] for example in examples}

    assert statuses == {"diagnosed", "needs-evidence"}


def test_safety_reviewer_documents_review_hash_sources() -> None:
    text = (SUBAGENT_ROOT / "safety-reviewer.md").read_text(encoding="utf-8")

    assert "traceHash: sha256 of the trace JSON file bytes" in text
    assert "scenarioHash: canonical_digest(scenario_hash_payload(scenario))" in text
    assert "locatorHash: canonical_digest(locators)" in text


def test_scenario_explorer_next_action_translates_to_act_plan() -> None:
    payload = {
        "status": "next-action",
        "action": "focus",
        "target": "login.username",
        "reason": "Username input is visible and enabled.",
        "postcondition": {
            "target": "login.username",
            "property": "focused",
            "equals": True,
        },
    }

    plan = command_plan_from_subagent_output("scenario-explorer", payload)

    assert plan == {
        "status": "ready",
        "command": "act",
        "requiredOptions": {
            "action": "focus",
            "target": "login.username",
            "postcondition": {
                "target": "login.username",
                "property": "focused",
                "equals": True,
            },
        },
    }


def test_scenario_explorer_wait_translates_to_act_plan() -> None:
    payload = {
        "status": "next-action",
        "action": "wait",
        "target": "profile.country",
        "reason": "Wait until the next control is enabled.",
        "postcondition": {
            "target": "profile.country",
            "property": "enabled",
            "equals": True,
        },
    }

    plan = command_plan_from_subagent_output("scenario-explorer", payload)

    assert plan["requiredOptions"]["action"] == "wait"
    assert plan["requiredOptions"]["postcondition"] == payload["postcondition"]


@pytest.mark.parametrize("action", ("rightClick", "doubleClick"))
def test_scenario_explorer_pointer_action_translates_to_act_plan(action: str) -> None:
    payload = {
        "status": "next-action",
        "action": action,
        "target": "history.record",
        "reason": "The history record is uniquely visible and enabled.",
        "postcondition": {
            "target": "history.record",
            "property": "checked",
            "equals": True,
        },
    }

    plan = command_plan_from_subagent_output("scenario-explorer", payload)

    assert plan["requiredOptions"] == {
        "action": action,
        "target": "history.record",
        "postcondition": payload["postcondition"],
    }


def test_scenario_explorer_drag_translates_delta_to_act_plan() -> None:
    payload = {
        "status": "next-action",
        "action": "drag",
        "target": "playback.timeline",
        "deltaX": 120,
        "deltaY": -4.5,
        "reason": "Move the playback timeline to the requested position.",
        "postcondition": {
            "target": "playback.timeline",
            "property": "currentIndex",
            "equals": 1,
        },
    }

    plan = command_plan_from_subagent_output("scenario-explorer", payload)

    assert plan["requiredOptions"] == {
        "action": "drag",
        "target": "playback.timeline",
        "deltaX": 120,
        "deltaY": -4.5,
        "postcondition": payload["postcondition"],
    }


@pytest.mark.parametrize(
    ("delta_x", "delta_y", "message"),
    (
        (0, 0, "drag action requires a non-zero delta"),
        (True, 1, "deltaX must be a finite number"),
        (float("inf"), 1, "deltaX must be a finite number"),
    ),
)
def test_scenario_explorer_drag_rejects_invalid_delta(
    delta_x: object,
    delta_y: object,
    message: str,
) -> None:
    payload = {
        "status": "next-action",
        "action": "drag",
        "target": "playback.timeline",
        "deltaX": delta_x,
        "deltaY": delta_y,
        "reason": "Move the playback timeline.",
        "postcondition": {
            "target": "playback.timeline",
            "property": "currentIndex",
            "equals": 1,
        },
    }

    with pytest.raises(ContractError, match=message):
        validate_subagent_output("scenario-explorer", payload)


def test_scenario_explorer_rejects_scenario_only_ensure_action() -> None:
    payload = {
        "status": "next-action",
        "action": "ensure",
        "target": "history.panel",
        "reason": "Ensure the history panel is visible.",
        "postcondition": {
            "target": "history.panel",
            "property": "visible",
            "equals": True,
        },
    }

    with pytest.raises(ContractError, match="Unsupported scenario-explorer action: ensure"):
        validate_subagent_output("scenario-explorer", payload)


def test_scenario_explorer_type_action_translates_value_to_act_plan() -> None:
    payload = {
        "status": "next-action",
        "action": "type",
        "target": "login.username",
        "reason": "Username input is visible and enabled.",
        "value": {"secretRef": "LOGIN_USERNAME"},
        "postcondition": {
            "target": "login.username",
            "property": "value",
            "equals": "[configured]",
        },
    }

    plan = command_plan_from_subagent_output("scenario-explorer", payload)

    assert plan["requiredOptions"] == {
        "action": "type",
        "target": "login.username",
        "value": {"secretRef": "LOGIN_USERNAME"},
        "postcondition": {
            "target": "login.username",
            "property": "value",
            "equals": "[configured]",
        },
    }


def test_scenario_explorer_select_action_translates_value_to_act_plan() -> None:
    payload = {
        "status": "next-action",
        "action": "select",
        "target": "profile.country",
        "reason": "Country selector is visible and enabled.",
        "value": "CN",
        "postcondition": {
            "target": "profile.country",
            "property": "value",
            "equals": "CN",
        },
    }

    plan = command_plan_from_subagent_output("scenario-explorer", payload)

    assert plan["requiredOptions"]["value"] == "CN"


def test_scenario_explorer_type_rejects_literal_secret_value() -> None:
    payload = {
        "status": "next-action",
        "action": "type",
        "target": "login.password",
        "reason": "Password input is visible and enabled.",
        "value": "raw-password",
        "postcondition": {
            "target": "login.password",
            "property": "value",
            "equals": "raw-password",
        },
    }

    with pytest.raises(ContractError, match="type action value must use secretRef"):
        validate_subagent_output("scenario-explorer", payload)


def test_safety_reviewer_translates_passed_report_to_review_plan() -> None:
    payload = {
        "apiVersion": "runtime-validation-runner-v3/v1",
        "kind": "SafetyReviewReport",
        "status": "passed",
        "reviewer": "safety-reviewer",
        "traceHash": "sha256:" + "a" * 64,
        "scenarioHash": "sha256:" + "b" * 64,
        "locatorHash": "sha256:" + "c" * 64,
        "blockingFindings": [],
        "nonBlockingFindings": [],
    }

    plan = command_plan_from_subagent_output("safety-reviewer", payload)

    assert plan == {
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


def test_failure_diagnoser_needs_evidence_translates_to_observe_plan() -> None:
    payload = {
        "status": "needs-evidence",
        "reason": "The failure needs current page state.",
        "neededEvidence": ["sanitized observe output"],
        "recommendedCommand": "observe",
        "safeToRerun": False,
    }

    plan = command_plan_from_subagent_output("failure-diagnoser", payload)

    assert plan == {
        "status": "ready",
        "command": "observe",
        "requiredOptions": {},
    }


def test_safety_reviewer_example_hashes_can_match_review_gate_inputs(tmp_path: Path) -> None:
    scenario = {
        "apiVersion": "runtime-validation-runner-v3/v1",
        "kind": "Scenario",
        "metadata": {
            "id": "LOGIN-SMOKE-001",
            "review": {"state": "generated", "reviewer": "scenario-explorer"},
        },
        "defaults": {"via": "bridge"},
        "steps": [{"action": "focus", "target": "login.username"}],
    }
    locators = {
        "apiVersion": "runtime-validation-runner-v3/v1",
        "kind": "LocatorSet",
        "metadata": {"app": "fixture"},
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
    trace_path = tmp_path / "trace.json"
    trace_path.write_text('{"apiVersion":"runtime-validation-runner-v3/v1"}', encoding="utf-8")
    trace_hash = "sha256:" + __import__("hashlib").sha256(trace_path.read_bytes()).hexdigest()
    report = {
        "apiVersion": "runtime-validation-runner-v3/v1",
        "kind": "SafetyReviewReport",
        "status": "passed",
        "reviewer": "safety-reviewer",
        "traceHash": trace_hash,
        "scenarioHash": canonical_digest(scenario_hash_payload(scenario)),
        "locatorHash": canonical_digest(locators),
        "blockingFindings": [],
        "nonBlockingFindings": [],
    }

    validate_subagent_output("safety-reviewer", report)


@pytest.mark.parametrize(
    ("role", "payload", "message"),
    [
        ("scenario-explorer", {"status": "next-action", "action": "click"}, "target"),
        ("safety-reviewer", {"status": "passed"}, "apiVersion"),
        ("failure-diagnoser", {"status": "diagnosed", "category": "bad"}, "category"),
        (
            "safety-reviewer",
            {
                "apiVersion": "runtime-validation-runner-v3/v1",
                "kind": "SafetyReviewReport",
                "status": "passed",
                "reviewer": "safety-reviewer",
                "traceHash": "not-a-hash",
                "scenarioHash": "sha256:" + "b" * 64,
                "locatorHash": "sha256:" + "c" * 64,
                "blockingFindings": [],
            },
            "traceHash",
        ),
        (
            "scenario-explorer",
            {
                "status": "blocked",
                "reason": "ambiguous",
                "unexpected": True,
            },
            "unexpected",
        ),
    ],
)
def test_subagent_contract_validator_rejects_unstable_outputs(
    role: str,
    payload: dict[str, object],
    message: str,
) -> None:
    with pytest.raises(ContractError, match=message):
        validate_subagent_output(role, payload)
