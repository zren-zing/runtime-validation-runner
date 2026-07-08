from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
import yaml

from rvr_v3.loader import load_locators, load_scenario
from rvr_v3.models import RuntimeConfig
from rvr_v3.review import promote_review
from rvr_v3.validation import validate_documents


ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "scripts" / "rvr_v3.py"
API_VERSION = "runtime-validation-runner-v3/v1"
REVIEWED_AT = "2026-07-07T00:00:00Z"


def run_cli(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(CLI), *args],
        cwd=ROOT,
        text=True,
        capture_output=True,
        check=False,
    )


def run_review(
    root: Path,
    scenario: Path,
    locators: Path,
    safety_report: Path,
    trace: Path,
    uniqueness_proof: Path,
    *,
    reviewed_at: str = REVIEWED_AT,
) -> int:
    result = run_cli(
        "review",
        "--automation-root",
        str(root),
        "--scenario",
        str(scenario),
        "--locators",
        str(locators),
        "--safety-report",
        str(safety_report),
        "--trace",
        str(trace),
        "--uniqueness-proof",
        str(uniqueness_proof),
        "--reviewed-at",
        reviewed_at,
    )
    return result.returncode


def review_args(
    root: Path,
    scenario: Path,
    locators: Path,
    safety_report: Path,
    trace: Path,
    uniqueness_proof: Path,
    *,
    reviewed_at: str = REVIEWED_AT,
) -> list[str]:
    return [
        "review",
        "--automation-root",
        str(root),
        "--scenario",
        str(scenario),
        "--locators",
        str(locators),
        "--safety-report",
        str(safety_report),
        "--trace",
        str(trace),
        "--uniqueness-proof",
        str(uniqueness_proof),
        "--reviewed-at",
        reviewed_at,
    ]


def arrange_review_root(
    tmp_path: Path,
    *,
    proof_mode: str = "fixture",
    trace_status: str = "passed",
    safety_status: str = "passed",
    proof_status: str = "passed",
    blocking_findings: list[dict[str, Any]] | None = None,
    scenario: dict[str, Any] | None = None,
) -> tuple[Path, Path, Path, Path, Path, Path]:
    root = tmp_path / "automation"
    scenario_path = root / "generated-scenario.yaml"
    locators_path = root / "generated-locators.yaml"
    trace_path = root / "build" / "rvr-v3" / "run-1" / "trace.json"
    safety_path = root / "review" / "safety-report.json"
    proof_path = root / "review" / "uniqueness-proof.json"
    runtime_path = root / "runtime.yaml"

    scenario_doc = scenario or scenario_payload()
    locators_doc = locators_payload()
    write_yaml(scenario_path, scenario_doc)
    write_yaml(locators_path, locators_doc)
    write_yaml(runtime_path, runtime_payload())
    write_json(trace_path, trace_payload(status=trace_status, proof_mode=proof_mode))

    scenario_hash = canonical_digest(scenario_hash_payload(scenario_doc))
    locator_hash = canonical_digest(locators_doc)
    trace_hash = file_hash(trace_path)
    write_json(
        safety_path,
        safety_report_payload(
            status=safety_status,
            trace_hash=trace_hash,
            scenario_hash=scenario_hash,
            locator_hash=locator_hash,
            blocking_findings=blocking_findings,
        ),
    )
    write_json(
        proof_path,
        uniqueness_proof_payload(
            status=proof_status,
            proof_mode=proof_mode,
            scenario_hash=scenario_hash,
            locator_hash=locator_hash,
        ),
    )
    return root, scenario_path, locators_path, safety_path, trace_path, proof_path


def scenario_payload(*, review: dict[str, Any] | None = None) -> dict[str, Any]:
    return {
        "apiVersion": API_VERSION,
        "kind": "Scenario",
        "metadata": {
            "id": "generated:focus username",
            "review": review or {"state": "generated", "reviewer": "generator"},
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
                    "sensitive": False,
                    "review": {"state": "generated", "reviewer": "generator"},
                }
            }
        },
    }


def locators_with_unused_target_payload() -> dict[str, Any]:
    payload = locators_payload()
    payload["locators"]["page.home"] = {
        "bridge": {
            "testId": "page.home",
            "role": "page",
            "review": {"state": "generated", "reviewer": "generator"},
        }
    }
    return payload


def trace_payload(*, status: str = "passed", proof_mode: str = "fixture") -> dict[str, Any]:
    return {
        "apiVersion": API_VERSION,
        "kind": "ActionTrace",
        "runId": "run-1",
        "scenarioId": "generated:focus username",
        "status": status,
        "proofMode": proof_mode,
        "entries": [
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
        "artifactHashes": {},
    }


def runtime_payload() -> dict[str, Any]:
    return {
        "apiVersion": API_VERSION,
        "kind": "RuntimeConfig",
        "metadata": {"app": "fixture-app"},
        "bridge": {"url": "fixture://local"},
        "evidence": {"mode": "redacted-summary"},
        "secrets": {},
    }


def safety_report_payload(
    *,
    status: str = "passed",
    trace_hash: str,
    scenario_hash: str,
    locator_hash: str,
    blocking_findings: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    return {
        "apiVersion": API_VERSION,
        "kind": "SafetyReviewReport",
        "status": status,
        "reviewer": "safety-reviewer",
        "traceHash": trace_hash,
        "scenarioHash": scenario_hash,
        "locatorHash": locator_hash,
        "blockingFindings": blocking_findings if blocking_findings is not None else [],
    }


def uniqueness_proof_payload(
    *,
    status: str = "passed",
    proof_mode: str = "fixture",
    scenario_hash: str,
    locator_hash: str,
    candidate_count: int = 1,
) -> dict[str, Any]:
    return {
        "apiVersion": API_VERSION,
        "kind": "UniquenessProof",
        "status": status,
        "proofMode": proof_mode,
        "scenarioHash": scenario_hash,
        "locatorHash": locator_hash,
        "fixtureHash": "sha256:" + ("0" * 64),
        "targets": [{"target": "login.username", "candidateCount": candidate_count}],
    }


def uniqueness_proof_for_targets(
    *,
    targets: list[str],
    scenario_hash: str,
    locator_hash: str,
    status: str = "passed",
    proof_mode: str = "fixture",
) -> dict[str, Any]:
    payload = uniqueness_proof_payload(
        status=status,
        proof_mode=proof_mode,
        scenario_hash=scenario_hash,
        locator_hash=locator_hash,
    )
    payload["targets"] = [
        {"target": target, "candidateCount": 1}
        for target in targets
    ]
    return payload


def test_review_rejects_missing_safety_report_only(tmp_path: Path) -> None:
    root, scenario, locators, safety, trace, proof = arrange_review_root(tmp_path)
    safety.unlink()

    assert run_review(root, scenario, locators, safety, trace, proof) == 1


def test_review_rejects_missing_required_cli_option(tmp_path: Path) -> None:
    root, scenario, locators, safety, trace, proof = arrange_review_root(tmp_path)

    result = run_cli(
        "review",
        "--automation-root",
        str(root),
        "--scenario",
        str(scenario),
        "--locators",
        str(locators),
        "--safety-report",
        str(safety),
        "--trace",
        str(trace),
    )

    assert result.returncode == 2
    assert "--uniqueness-proof" in result.stderr


def test_review_rejects_missing_trace_only(tmp_path: Path) -> None:
    root, scenario, locators, safety, trace, proof = arrange_review_root(tmp_path)
    trace.unlink()

    assert run_review(root, scenario, locators, safety, trace, proof) == 1


def test_review_rejects_missing_uniqueness_proof_only(tmp_path: Path) -> None:
    root, scenario, locators, safety, trace, proof = arrange_review_root(tmp_path)
    proof.unlink()

    assert run_review(root, scenario, locators, safety, trace, proof) == 1


def test_review_rejects_safety_report_with_blocking_findings(tmp_path: Path) -> None:
    root, scenario, locators, safety, trace, proof = arrange_review_root(
        tmp_path,
        blocking_findings=[{"severity": "high", "message": "unsafe target"}],
    )

    assert run_review(root, scenario, locators, safety, trace, proof) == 2


def test_review_rejects_failed_trace(tmp_path: Path) -> None:
    root, scenario, locators, safety, trace, proof = arrange_review_root(
        tmp_path,
        trace_status="failed",
    )

    assert run_review(root, scenario, locators, safety, trace, proof) == 2


def test_review_rejects_mismatched_trace_hash(tmp_path: Path) -> None:
    root, scenario, locators, safety, trace, proof = arrange_review_root(tmp_path)
    report = read_json(safety)
    report["traceHash"] = "sha256:not-the-current-trace"
    write_json(safety, report)

    assert run_review(root, scenario, locators, safety, trace, proof) == 2


def test_review_rejects_mismatched_uniqueness_proof_hash(tmp_path: Path) -> None:
    root, scenario, locators, safety, trace, proof = arrange_review_root(tmp_path)
    proof_doc = read_json(proof)
    proof_doc["locatorHash"] = "sha256:not-the-current-locators"
    write_json(proof, proof_doc)

    assert run_review(root, scenario, locators, safety, trace, proof) == 2


def test_review_rejects_uniqueness_proof_with_invalid_fixture_hash(tmp_path: Path) -> None:
    root, scenario, locators, safety, trace, proof = arrange_review_root(tmp_path)
    proof_doc = read_json(proof)
    proof_doc["fixtureHash"] = "not-a-sha256-digest"
    write_json(proof, proof_doc)

    assert run_review(root, scenario, locators, safety, trace, proof) == 2


def test_review_rejects_uniqueness_proof_missing_step_target(tmp_path: Path) -> None:
    root, scenario, locators, safety, trace, proof = arrange_review_root(tmp_path)
    locators_doc = locators_with_unused_target_payload()
    write_yaml(locators, locators_doc)
    scenario_doc = read_yaml(scenario)
    locator_hash = canonical_digest(locators_doc)
    scenario_hash = canonical_digest(scenario_hash_payload(scenario_doc))
    write_json(
        safety,
        safety_report_payload(
            trace_hash=file_hash(trace),
            scenario_hash=scenario_hash,
            locator_hash=locator_hash,
        ),
    )
    write_json(
        proof,
        uniqueness_proof_for_targets(
            targets=["page.home"],
            scenario_hash=scenario_hash,
            locator_hash=locator_hash,
        ),
    )

    assert run_review(root, scenario, locators, safety, trace, proof) == 2


def test_review_rejects_manual_review_state_without_stamp(tmp_path: Path) -> None:
    manual_scenario = scenario_payload(review={"state": "reviewed", "reviewer": "alice"})
    root, scenario, locators, safety, trace, proof = arrange_review_root(
        tmp_path,
        scenario=manual_scenario,
    )

    assert run_review(root, scenario, locators, safety, trace, proof) == 2


def test_review_promotes_scenario_and_locators_to_reviewed(tmp_path: Path) -> None:
    root, scenario, locators, safety, trace, proof = arrange_review_root(tmp_path)

    assert run_review(root, scenario, locators, safety, trace, proof) == 0

    reviewed_scenario = read_yaml(scenario)
    reviewed_locators = read_yaml(locators)
    scenario_review = reviewed_scenario["metadata"]["review"]
    locator_review = reviewed_locators["locators"]["login.username"]["bridge"]["review"]
    assert scenario_review["state"] == "reviewed"
    assert scenario_review["reviewer"] == "safety-reviewer"
    assert scenario_review["reviewStamp"]["reviewedAt"] == REVIEWED_AT
    assert scenario_review["reviewStamp"]["traceHash"] == file_hash(trace)
    assert scenario_review["reviewStamp"]["scenarioHash"] == canonical_digest(
        scenario_hash_payload(reviewed_scenario)
    )
    assert scenario_review["reviewStamp"]["locatorHash"] == canonical_digest(reviewed_locators)
    assert locator_review["state"] == "reviewed"
    assert locator_review["reviewer"] == "safety-reviewer"
    assert locator_review["reviewStamp"]["traceHash"] == file_hash(trace)
    assert_promoted_documents_validate(root, scenario, locators)


def test_review_json_success_output(tmp_path: Path) -> None:
    root, scenario, locators, safety, trace, proof = arrange_review_root(tmp_path)

    result = run_cli(*review_args(root, scenario, locators, safety, trace, proof), "--json")

    payload = json.loads(result.stdout)
    assert result.returncode == 0
    assert payload["ok"] is True
    assert payload["command"] == "review"
    assert payload["proofMode"] == "fixture"
    assert payload["releaseReady"] is False


def test_review_json_error_output(tmp_path: Path) -> None:
    root, scenario, locators, safety, trace, proof = arrange_review_root(tmp_path)
    report = read_json(safety)
    report["status"] = "failed"
    write_json(safety, report)

    result = run_cli(*review_args(root, scenario, locators, safety, trace, proof), "--json")

    payload = json.loads(result.stdout)
    assert result.returncode == 2
    assert payload == {
        "ok": False,
        "command": "review",
        "error": "Safety report must have passed status: failed",
    }


def test_review_promoted_documents_pass_validation(tmp_path: Path) -> None:
    root, scenario, locators, safety, trace, proof = arrange_review_root(tmp_path)

    assert run_review(root, scenario, locators, safety, trace, proof) == 0

    result = run_cli(
        "validate",
        "--automation-root",
        str(root),
        "--scenario",
        str(scenario.relative_to(root)),
        "--locators",
        str(locators.relative_to(root)),
        "--runtime-config",
        "runtime.yaml",
    )
    assert result.returncode == 0, result.stderr


def test_review_uniqueness_proof_must_cover_scenario_targets_not_unused_locators(tmp_path: Path) -> None:
    root, scenario, locators, safety, trace, proof = arrange_review_root(tmp_path)
    locators_doc = locators_with_unused_target_payload()
    write_yaml(locators, locators_doc)
    scenario_doc = read_yaml(scenario)
    scenario_hash = canonical_digest(scenario_hash_payload(scenario_doc))
    locator_hash = canonical_digest(locators_doc)
    trace_hash = file_hash(trace)
    write_json(
        safety,
        safety_report_payload(
            trace_hash=trace_hash,
            scenario_hash=scenario_hash,
            locator_hash=locator_hash,
        ),
    )
    write_json(
        proof,
        uniqueness_proof_payload(
            proof_mode="fixture",
            scenario_hash=scenario_hash,
            locator_hash=locator_hash,
        ),
    )

    assert run_review(root, scenario, locators, safety, trace, proof) == 0


def test_review_accepts_generated_uniqueness_proof(tmp_path: Path) -> None:
    from rvr_v3.uniqueness import prove_locators

    root, scenario, locators, safety, trace, proof = arrange_review_root(tmp_path)
    fixture = root / "fixtures" / "bridge-tree-login.json"
    write_json(
        fixture,
        {
            "page": "page.login",
            "state": {"currentPage": "page.login"},
            "targets": [
                {
                    "testId": "login.username",
                    "role": "textbox",
                    "page": "page.login",
                    "visible": True,
                    "enabled": True,
                }
            ],
        },
    )
    prove_locators(
        automation_root=root,
        scenario=scenario,
        locators=locators,
        fixture=fixture,
        output_dir=proof.parent,
    )

    assert run_review(root, scenario, locators, safety, trace, proof) == 0


def test_review_rejects_uniqueness_proof_for_stale_locators(tmp_path: Path) -> None:
    from rvr_v3.uniqueness import prove_locators

    root, scenario, locators, safety, trace, proof = arrange_review_root(tmp_path)
    fixture = root / "fixtures" / "bridge-tree-login.json"
    write_json(
        fixture,
        {
            "page": "page.login",
            "state": {"currentPage": "page.login"},
            "targets": [
                {
                    "testId": "login.username",
                    "role": "textbox",
                    "page": "page.login",
                    "visible": True,
                    "enabled": True,
                }
            ],
        },
    )
    prove_locators(
        automation_root=root,
        scenario=scenario,
        locators=locators,
        fixture=fixture,
        output_dir=proof.parent,
    )
    locator_doc = read_yaml(locators)
    locator_doc["locators"]["login.username"]["bridge"]["role"] = "input"
    write_yaml(locators, locator_doc)

    assert run_review(root, scenario, locators, safety, trace, proof) == 2


def test_review_with_fixture_proof_sets_release_ready_false(tmp_path: Path) -> None:
    root, scenario, locators, safety, trace, proof = arrange_review_root(
        tmp_path,
        proof_mode="fixture",
    )

    assert run_review(root, scenario, locators, safety, trace, proof) == 0

    reviewed_scenario = read_yaml(scenario)
    assert reviewed_scenario["metadata"]["proofMode"] == "fixture"
    assert reviewed_scenario["metadata"]["releaseReady"] is False


def test_review_with_live_proof_can_set_release_ready_true(tmp_path: Path) -> None:
    root, scenario, locators, safety, trace, proof = arrange_review_root(
        tmp_path,
        proof_mode="live",
    )

    assert run_review(root, scenario, locators, safety, trace, proof) == 0

    reviewed_scenario = read_yaml(scenario)
    assert reviewed_scenario["metadata"]["proofMode"] == "live"
    assert reviewed_scenario["metadata"]["releaseReady"] is True


def test_review_rolls_back_locators_when_scenario_write_fails(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root, scenario, locators, safety, trace, proof = arrange_review_root(tmp_path)
    original_locators = locators.read_text(encoding="utf-8")
    original_replace = Path.replace

    def replace_with_scenario_failure(
        path: Path,
        target: str | Path,
    ) -> Path:
        if Path(target) == scenario:
            raise OSError("simulated scenario write failure")
        return original_replace(path, target)

    monkeypatch.setattr(Path, "replace", replace_with_scenario_failure)

    with pytest.raises(OSError, match="simulated scenario write failure"):
        promote_review(
            automation_root=root,
            scenario=scenario,
            locators=locators,
            safety_report=safety,
            trace=trace,
            uniqueness_proof=proof,
            reviewed_at=REVIEWED_AT,
        )

    assert locators.read_text(encoding="utf-8") == original_locators


def test_review_rolls_back_scenario_when_locator_write_fails(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root, scenario, locators, safety, trace, proof = arrange_review_root(tmp_path)
    original_scenario = scenario.read_text(encoding="utf-8")
    original_locators = locators.read_text(encoding="utf-8")
    original_replace = Path.replace

    def replace_with_locator_failure(
        path: Path,
        target: str | Path,
    ) -> Path:
        if Path(target) == locators:
            raise OSError("simulated locator write failure")
        return original_replace(path, target)

    monkeypatch.setattr(Path, "replace", replace_with_locator_failure)

    with pytest.raises(OSError, match="simulated locator write failure"):
        promote_review(
            automation_root=root,
            scenario=scenario,
            locators=locators,
            safety_report=safety,
            trace=trace,
            uniqueness_proof=proof,
            reviewed_at=REVIEWED_AT,
        )

    assert scenario.read_text(encoding="utf-8") == original_scenario
    assert locators.read_text(encoding="utf-8") == original_locators


@pytest.mark.parametrize("option", ["--safety-report", "--trace", "--uniqueness-proof"])
def test_review_rejects_json_artifact_path_outside_automation_root(
    tmp_path: Path,
    option: str,
) -> None:
    root, scenario, locators, safety, trace, proof = arrange_review_root(tmp_path)
    outside = tmp_path / "outside.json"
    outside.write_text("{}", encoding="utf-8")
    args = {
        "--safety-report": str(safety),
        "--trace": str(trace),
        "--uniqueness-proof": str(proof),
    }
    args[option] = str(outside)

    result = run_cli(
        "review",
        "--automation-root",
        str(root),
        "--scenario",
        str(scenario),
        "--locators",
        str(locators),
        "--safety-report",
        args["--safety-report"],
        "--trace",
        args["--trace"],
        "--uniqueness-proof",
        args["--uniqueness-proof"],
        "--reviewed-at",
        REVIEWED_AT,
    )

    assert result.returncode == 1
    assert "Path escapes automation root" in result.stderr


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
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    return f"sha256:{digest}"


def canonical_digest(value: Any) -> str:
    canonical = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return f"sha256:{hashlib.sha256(canonical.encode('utf-8')).hexdigest()}"


def scenario_hash_payload(raw: dict[str, Any]) -> dict[str, Any]:
    return drop_nested_key(raw, ("metadata", "review", "reviewStamp"))


def drop_nested_key(value: Any, path: tuple[str, ...]) -> Any:
    if isinstance(value, list):
        return [drop_nested_key(item, path) for item in value]
    if not isinstance(value, dict):
        return value

    copied: dict[str, Any] = {}
    for key, item in value.items():
        if path and key == path[0]:
            if len(path) == 1:
                continue
            copied[key] = drop_nested_key(item, path[1:])
        else:
            copied[key] = drop_nested_key(item, path)
    return copied


def assert_promoted_documents_validate(root: Path, scenario: Path, locators: Path) -> None:
    validate_documents(
        load_scenario(root, scenario),
        load_locators(root, locators),
        RuntimeConfig(
            path=root / "runtime.yaml",
            api_version=API_VERSION,
            kind="RuntimeConfig",
            metadata={"id": "test-runtime"},
            raw={
                "apiVersion": API_VERSION,
                "kind": "RuntimeConfig",
                "metadata": {"id": "test-runtime"},
                "evidence": {"mode": "redacted-summary"},
                "secrets": {},
            },
        ),
    )
