from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
import yaml

from rvr_v3.review import _canonical_digest, _scenario_hash_payload
from rvr_v3.uniqueness import UniquenessProofError, prove_locators


ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "scripts" / "rvr_v3.py"
API_VERSION = "runtime-validation-runner-v3/v1"


def run_cli(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(CLI), *args],
        cwd=ROOT,
        text=True,
        capture_output=True,
        check=False,
    )


def test_prove_locators_writes_fixture_uniqueness_proof(tmp_path: Path) -> None:
    root, scenario, locators, fixture = arrange_uniqueness_root(tmp_path)
    output_dir = root / "review"

    result = prove_locators(
        automation_root=root,
        scenario=scenario,
        locators=locators,
        fixture=fixture,
        output_dir=output_dir,
    )

    proof_path = output_dir / "uniqueness-proof.json"
    proof = read_json(proof_path)
    assert result["proofPath"] == str(proof_path)
    assert proof == {
        "apiVersion": API_VERSION,
        "kind": "UniquenessProof",
        "status": "passed",
        "proofMode": "fixture",
        "scenarioHash": _canonical_digest(_scenario_hash_payload(read_yaml(scenario))),
        "locatorHash": _canonical_digest(read_yaml(locators)),
        "fixtureHash": file_hash(fixture),
        "targets": [{"target": "login.username", "candidateCount": 1}],
    }


def test_prove_locators_includes_ensure_fallback_target(tmp_path: Path) -> None:
    root, scenario, locators, fixture = arrange_uniqueness_root(tmp_path)
    scenario_doc = read_yaml(scenario)
    scenario_doc["steps"] = [
        {
            "action": "ensure",
            "target": "login.username",
            "property": "visible",
            "equals": True,
            "whenFalse": {"action": "click", "target": "login.submit"},
        }
    ]
    locator_doc = read_yaml(locators)
    locator_doc["locators"]["login.submit"] = {
        "bridge": {
            "testId": "login.submit",
            "role": "button",
            "page": "page.login",
            "review": {"state": "generated", "reviewer": "generator"},
        }
    }
    fixture_doc = read_json(fixture)
    fixture_doc["targets"].append(target_payload("login.submit"))
    fixture_doc["targets"][-1]["role"] = "button"
    write_yaml(scenario, scenario_doc)
    write_yaml(locators, locator_doc)
    write_json(fixture, fixture_doc)

    prove_locators(
        automation_root=root,
        scenario=scenario,
        locators=locators,
        fixture=fixture,
        output_dir=root / "review",
    )

    assert read_json(root / "review" / "uniqueness-proof.json")["targets"] == [
        {"target": "login.submit", "candidateCount": 1},
        {"target": "login.username", "candidateCount": 1},
    ]


def test_prove_locators_rejects_duplicate_visible_targets(tmp_path: Path) -> None:
    root, scenario, locators, fixture = arrange_uniqueness_root(
        tmp_path,
        fixture_doc=fixture_payload(
            targets=[
                target_payload("login.username"),
                target_payload("login.username"),
            ]
        ),
    )
    output_dir = root / "review"

    with pytest.raises(UniquenessProofError, match="is not unique"):
        prove_locators(
            automation_root=root,
            scenario=scenario,
            locators=locators,
            fixture=fixture,
            output_dir=output_dir,
        )

    assert not (output_dir / "uniqueness-proof.json").exists()


def test_prove_locators_counts_unique_hidden_assertion_target(tmp_path: Path) -> None:
    hidden_target = target_payload("login.username")
    hidden_target["visible"] = False
    root, scenario, locators, fixture = arrange_uniqueness_root(
        tmp_path,
        fixture_doc=fixture_payload(targets=[hidden_target]),
    )

    prove_locators(
        automation_root=root,
        scenario=scenario,
        locators=locators,
        fixture=fixture,
        output_dir=root / "review",
    )

    assert read_json(root / "review" / "uniqueness-proof.json")["targets"] == [
        {"target": "login.username", "candidateCount": 1}
    ]


def test_prove_locators_rejects_missing_target(tmp_path: Path) -> None:
    root, scenario, locators, fixture = arrange_uniqueness_root(
        tmp_path,
        fixture_doc=fixture_payload(targets=[]),
    )
    output_dir = root / "review"

    with pytest.raises(UniquenessProofError, match="not found"):
        prove_locators(
            automation_root=root,
            scenario=scenario,
            locators=locators,
            fixture=fixture,
            output_dir=output_dir,
        )

    assert not (output_dir / "uniqueness-proof.json").exists()


def test_prove_locators_hashes_current_scenario_and_locators(tmp_path: Path) -> None:
    root, scenario, locators, fixture = arrange_uniqueness_root(tmp_path)
    scenario_doc = read_yaml(scenario)
    scenario_doc["metadata"]["review"] = {
        "state": "reviewed",
        "reviewStamp": {"scenarioHash": "sha256:stale"},
    }
    write_yaml(scenario, scenario_doc)
    locator_doc = read_yaml(locators)
    locator_doc["locators"]["unused.target"] = {
        "bridge": {"testId": "unused.target", "role": "button", "review": {"state": "generated"}}
    }
    write_yaml(locators, locator_doc)

    prove_locators(
        automation_root=root,
        scenario=scenario,
        locators=locators,
        fixture=fixture,
        output_dir=root / "review",
    )

    proof = read_json(root / "review" / "uniqueness-proof.json")
    assert proof["scenarioHash"] == _canonical_digest(_scenario_hash_payload(scenario_doc))
    assert proof["locatorHash"] == _canonical_digest(locator_doc)
    assert proof["fixtureHash"] == file_hash(fixture)
    assert proof["targets"] == [{"target": "login.username", "candidateCount": 1}]


def test_prove_locators_hashes_current_fixture_bytes(tmp_path: Path) -> None:
    root, scenario, locators, fixture = arrange_uniqueness_root(tmp_path)
    initial_hash = file_hash(fixture)

    prove_locators(
        automation_root=root,
        scenario=scenario,
        locators=locators,
        fixture=fixture,
        output_dir=root / "review",
    )

    assert read_json(root / "review" / "uniqueness-proof.json")["fixtureHash"] == initial_hash


def test_prove_locators_cli_writes_json_result(tmp_path: Path) -> None:
    root, scenario, locators, fixture = arrange_uniqueness_root(tmp_path)

    result = run_cli(
        "prove-locators",
        "--automation-root",
        str(root),
        "--scenario",
        str(scenario),
        "--locators",
        str(locators),
        "--fixture",
        str(fixture),
        "--output-dir",
        str(root / "review"),
        "--json",
    )

    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    assert payload["ok"] is True
    assert payload["command"] == "prove-locators"
    assert payload["proofPath"] == str(root / "review" / "uniqueness-proof.json")


def test_prove_locators_cli_json_reports_load_error_for_root_escape(tmp_path: Path) -> None:
    root, scenario, locators, _fixture = arrange_uniqueness_root(tmp_path)
    outside_fixture = tmp_path / "outside-fixture.json"
    write_json(outside_fixture, fixture_payload())

    result = run_cli(
        "prove-locators",
        "--automation-root",
        str(root),
        "--scenario",
        str(scenario),
        "--locators",
        str(locators),
        "--fixture",
        str(outside_fixture),
        "--output-dir",
        str(root / "review"),
        "--json",
    )

    payload = json.loads(result.stdout)
    assert result.returncode == 1
    assert payload["ok"] is False
    assert payload["command"] == "prove-locators"
    assert "Path escapes automation root" in payload["error"]
    assert not (root / "review" / "uniqueness-proof.json").exists()


def test_prove_locators_rejects_non_fixture_proof_mode(tmp_path: Path) -> None:
    root, scenario, locators, fixture = arrange_uniqueness_root(tmp_path)

    with pytest.raises(UniquenessProofError, match="supports only fixture proof mode"):
        prove_locators(
            automation_root=root,
            scenario=scenario,
            locators=locators,
            fixture=fixture,
            output_dir=root / "review",
            proof_mode="live",
        )

    assert not (root / "review" / "uniqueness-proof.json").exists()


def arrange_uniqueness_root(
    tmp_path: Path,
    *,
    fixture_doc: dict[str, Any] | None = None,
) -> tuple[Path, Path, Path, Path]:
    root = tmp_path / "automation"
    scenario = root / "generated-scenario.yaml"
    locators = root / "generated-locators.yaml"
    fixture = root / "fixtures" / "bridge-tree-login.json"
    write_yaml(scenario, scenario_payload())
    write_yaml(locators, locators_payload())
    write_json(fixture, fixture_doc or fixture_payload())
    return root, scenario, locators, fixture


def scenario_payload() -> dict[str, Any]:
    return {
        "apiVersion": API_VERSION,
        "kind": "Scenario",
        "metadata": {
            "id": "generated:focus username",
            "review": {"state": "generated", "reviewer": "generator"},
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
                    "role": "textbox",
                    "page": "page.login",
                    "sensitive": False,
                    "review": {"state": "generated", "reviewer": "generator"},
                }
            }
        },
    }


def fixture_payload(*, targets: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    return {
        "page": "page.login",
        "state": {"currentPage": "page.login"},
        "targets": targets if targets is not None else [target_payload("login.username")],
    }


def target_payload(test_id: str) -> dict[str, Any]:
    return {
        "testId": test_id,
        "role": "textbox",
        "page": "page.login",
        "visible": True,
        "enabled": True,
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
