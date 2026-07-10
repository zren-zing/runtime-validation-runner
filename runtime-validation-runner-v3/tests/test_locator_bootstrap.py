from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
import yaml

from rvr_v3.cli import main
from rvr_v3.locator_bootstrap import LocatorBootstrapError, bootstrap_locators
from rvr_v3.review import _canonical_digest, _scenario_hash_payload
from rvr_v3.subagent_workflow import InMemorySubAgentIO, author


API_VERSION = "runtime-validation-runner-v3/v1"


def test_bootstrap_locators_from_fixture_tree(tmp_path: Path) -> None:
    root, _runtime, fixture, output_dir = arrange_root(tmp_path)

    result = bootstrap_locators(
        automation_root=root,
        fixture=fixture.relative_to(root),
        output_dir=output_dir.relative_to(root),
    )

    candidate_path = output_dir / "generated-locator-candidates.yaml"
    candidates = read_yaml(candidate_path)
    assert result["candidatePath"] == str(candidate_path)
    assert candidates["kind"] == "LocatorSet"
    assert list(candidates["locators"]) == ["login.submit", "login.username"]
    assert candidates["locators"]["login.username"]["bridge"] == {
        "testId": "login.username",
        "objectName": "usernameField",
        "page": "page.login",
        "role": "input",
        "sensitive": False,
        "review": {"state": "generated", "reviewer": "locator-bootstrap"},
    }
    assert candidates["locators"]["login.submit"]["bridge"]["testId"] == "login.submit"
    assert "text" not in yaml.safe_dump(candidates)
    assert "raw-fixture-token" not in yaml.safe_dump(candidates)


def test_bootstrap_locators_marks_all_locators_generated(tmp_path: Path) -> None:
    root, _runtime, fixture, output_dir = arrange_root(tmp_path)

    bootstrap_locators(
        automation_root=root,
        fixture=fixture.relative_to(root),
        output_dir=output_dir.relative_to(root),
    )

    candidates = read_yaml(output_dir / "generated-locator-candidates.yaml")
    assert candidates["locators"]
    assert {
        locator["bridge"]["review"]["state"]
        for locator in candidates["locators"].values()
    } == {"generated"}
    assert "reviewed" not in yaml.safe_dump(candidates)


def test_bootstrap_locators_rejects_ambiguous_duplicate_test_ids(tmp_path: Path) -> None:
    root, _runtime, fixture, output_dir = arrange_root(tmp_path)
    payload = fixture_payload()
    duplicate = dict(payload["tree"]["elements"][0])
    duplicate["objectName"] = "usernameFieldClone"
    payload["tree"]["elements"].append(duplicate)
    write_json(fixture, payload)

    with pytest.raises(LocatorBootstrapError, match="Duplicate visible locator candidate"):
        bootstrap_locators(
            automation_root=root,
            fixture=fixture.relative_to(root),
            output_dir=output_dir.relative_to(root),
        )

    assert not (output_dir / "generated-locator-candidates.yaml").exists()


def test_author_can_start_with_locator_candidates_instead_of_reviewed_locators(tmp_path: Path) -> None:
    root, runtime, fixture, output_dir = arrange_root(tmp_path)

    result = author(
        automation_root=root,
        goal="Focus username",
        locators=None,
        bootstrap_locators=True,
        runtime_config=runtime.relative_to(root),
        fixture=fixture.relative_to(root),
        output_dir=output_dir.relative_to(root),
        generated_output_dir="generated",
        subagent_io=AutoSafetySubAgentIO([next_focus_payload(), complete_payload()]),
    )

    candidates = read_yaml(output_dir / "generated" / "generated-locator-candidates.yaml")
    generated_locators = read_yaml(Path(result["locatorPath"]))
    reviewed_locators = read_yaml(Path(result["reviewedLocatorPath"]))
    assert candidates["locators"]["login.username"]["bridge"]["review"]["state"] == "generated"
    assert generated_locators["locators"]["login.username"]["bridge"]["review"]["state"] == "generated"
    assert reviewed_locators["locators"]["login.username"]["bridge"]["review"]["state"] == "reviewed"


def test_author_does_not_require_user_to_handwrite_generated_locator_artifacts(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    root, runtime, fixture, output_dir = arrange_root(tmp_path)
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
            "--bootstrap-locators",
            "--runtime-config",
            str(runtime.relative_to(root)),
            "--fixture",
            str(fixture.relative_to(root)),
            "--output-dir",
            str(output_dir.relative_to(root)),
            "--generated-output-dir",
            "generated",
            "--subagent-script",
            str(script.relative_to(root)),
            "--json",
        ]
    )

    payload = json.loads(capsys.readouterr().out)
    assert status == 0
    assert payload["ok"] is True
    assert Path(payload["locatorCandidatePath"]).is_file()
    assert Path(payload["locatorPath"]).is_file()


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


def arrange_root(tmp_path: Path) -> tuple[Path, Path, Path, Path]:
    root = tmp_path / "automation"
    runtime = write_yaml(root / "runtime.yaml", runtime_payload())
    fixture = write_json(root / "fixture.json", fixture_payload())
    output_dir = root / "build" / "rvr-v3"
    return root, runtime, fixture, output_dir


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
                    "objectName": "usernameField",
                    "role": "input",
                    "name": "Username",
                    "text": "Username",
                    "page": "page.login",
                    "visible": True,
                    "enabled": True,
                    "bounds": {"x": 10, "y": 20, "width": 200, "height": 30},
                    "onFocus": {
                        "state": {"focusedTarget": "login.username"},
                        "properties": {"focused": True},
                    },
                },
                {
                    "testId": "login.submit",
                    "objectName": "submitButton",
                    "role": "button",
                    "name": "Sign in",
                    "text": "Sign in",
                    "page": "page.login",
                    "visible": True,
                    "enabled": True,
                    "bounds": {"x": 10, "y": 60, "width": 120, "height": 30},
                },
            ],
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
    import hashlib

    return f"sha256:{hashlib.sha256(path.read_bytes()).hexdigest()}"
