from __future__ import annotations

import hashlib
import json
from copy import deepcopy
from pathlib import Path

import yaml

from rvr_v3.cli import main


def write_json(path: Path, payload: dict[str, object]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return path


def write_yaml(path: Path, payload: dict[str, object]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(payload, sort_keys=True), encoding="utf-8")
    return path


def read_json(path: Path) -> dict[str, object]:
    return json.loads(path.read_text(encoding="utf-8"))


def canonical_digest(value: object) -> str:
    canonical = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return f"sha256:{hashlib.sha256(canonical.encode('utf-8')).hexdigest()}"


def scenario_hash_payload(scenario: dict[str, object]) -> dict[str, object]:
    payload = deepcopy(scenario)
    metadata = payload.get("metadata")
    if isinstance(metadata, dict):
        review = metadata.get("review")
        if isinstance(review, dict):
            metadata["review"] = {key: value for key, value in review.items() if key != "reviewStamp"}
    return payload


def reviewed_scenario(locators: dict[str, object]) -> dict[str, object]:
    scenario: dict[str, object] = {
        "apiVersion": "runtime-validation-runner-v3/v1",
        "kind": "Scenario",
        "metadata": {
            "id": "scenario.login",
            "proofMode": "fixture",
            "review": {
                "state": "reviewed",
                "reviewer": "release-gate-test",
                "reviewStamp": {
                    "reviewedAt": "2026-07-06T00:00:00Z",
                    "scenarioHash": "",
                    "locatorHash": canonical_digest(locators),
                    "proofMode": "fixture",
                },
            },
        },
        "steps": [
            {
                "action": "focus",
                "target": "login.username",
                "postcondition": {
                    "target": "login.username",
                    "property": "focused",
                    "equals": True,
                },
            },
            {
                "action": "click",
                "target": "login.submit",
                "postcondition": {
                    "target": "page.home",
                    "property": "visible",
                    "equals": True,
                },
            },
        ],
    }
    stamp = scenario["metadata"]["review"]["reviewStamp"]  # type: ignore[index]
    stamp["scenarioHash"] = canonical_digest(scenario_hash_payload(scenario))  # type: ignore[index]
    return scenario


def locator_payload() -> dict[str, object]:
    review = {
        "state": "reviewed",
        "reviewer": "release-gate-test",
        "reviewStamp": {
            "reviewedAt": "2026-07-06T00:00:00Z",
            "traceHash": "sha256:trace",
        },
    }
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
                    "review": review,
                }
            },
            "login.submit": {
                "bridge": {
                    "testId": "login.submit",
                    "page": "page.login",
                    "role": "button",
                    "review": review,
                }
            },
            "page.home": {
                "bridge": {
                    "testId": "page.home",
                    "page": "page.home",
                    "role": "page",
                    "review": review,
                }
            },
        },
    }


def runtime_payload() -> dict[str, object]:
    return {
        "apiVersion": "runtime-validation-runner-v3/v1",
        "kind": "RuntimeConfig",
        "metadata": {"env": "test"},
        "evidence": {"mode": "redacted-summary"},
    }


def fixture_payload() -> dict[str, object]:
    return {
        "apiVersion": "runtime-validation-runner-v3/v1",
        "state": {
            "appId": "fixture-app",
            "bridgeSessionId": "fixture-session",
            "currentPage": "page.login",
        },
        "tree": {
            "page": "page.login",
            "elements": [
                {
                    "testId": "login.username",
                    "role": "input",
                    "page": "page.login",
                    "visible": True,
                    "enabled": True,
                    "bounds": {"x": 10, "y": 20, "width": 200, "height": 30},
                    "onFocus": {"properties": {"focused": True}},
                },
                {
                    "testId": "login.submit",
                    "role": "button",
                    "page": "page.login",
                    "visible": True,
                    "enabled": True,
                    "bounds": {"x": 10, "y": 70, "width": 100, "height": 30},
                    "onClick": {"state": {"currentPage": "page.home"}},
                },
                {
                    "testId": "page.home",
                    "role": "page",
                    "page": "page.home",
                    "visible": True,
                    "enabled": True,
                    "bounds": {"x": 0, "y": 0, "width": 640, "height": 480},
                },
            ],
        },
    }


def arrange_root(tmp_path: Path) -> tuple[Path, Path, Path, Path, Path, Path]:
    root = tmp_path / "automation"
    locators_doc = locator_payload()
    scenario_doc = reviewed_scenario(locators_doc)
    scenario_path = write_yaml(root / "scenario.yaml", scenario_doc)
    locators_path = write_yaml(root / "locators.yaml", locators_doc)
    runtime_path = write_yaml(root / "runtime.yaml", runtime_payload())
    fixture_path = write_json(root / "fixture.json", fixture_payload())
    output_dir = root / "build" / "rvr-v3"
    return root, scenario_path, locators_path, runtime_path, fixture_path, output_dir


def run_release_gate(
    root: Path,
    scenario: Path,
    locators: Path,
    runtime: Path,
    fixture: Path,
    output_dir: Path,
    *extra: str,
) -> int:
    try:
        return main(
            [
                "release-gate",
                "--automation-root",
                str(root),
                "--scenario",
                str(scenario.relative_to(root)),
                "--locators",
                str(locators.relative_to(root)),
                "--runtime-config",
                str(runtime.relative_to(root)),
                "--fixture",
                str(fixture.relative_to(root)),
                "--output-dir",
                str(output_dir.relative_to(root)),
                *extra,
            ]
        )
    except SystemExit as error:
        return int(error.code) if isinstance(error.code, int) else 1


def live_success_record(
    root: Path,
    scenario: Path,
    locators: Path,
    *,
    scenario_hash: str | None = None,
    locator_hash: str | None = None,
) -> Path:
    scenario_doc = yaml.safe_load(scenario.read_text(encoding="utf-8"))
    locators_doc = yaml.safe_load(locators.read_text(encoding="utf-8"))
    return write_json(
        root / "live-success.json",
        {
            "apiVersion": "runtime-validation-runner-v3/v1",
            "kind": "RunResult",
            "scenarioId": "scenario.login",
            "proofMode": "live",
            "executionStatus": "passed",
            "scenarioHash": scenario_hash or canonical_digest(scenario_hash_payload(scenario_doc)),
            "locatorHash": locator_hash or canonical_digest(locators_doc),
        },
    )


def fixture_run_result(
    root: Path,
    *,
    proof_mode: str = "fixture",
    execution_status: str = "passed",
    status_only: bool = False,
) -> Path:
    payload = {
        "apiVersion": "runtime-validation-runner-v3/v1",
        "kind": "RunResult",
        "runId": "run-fixture",
        "scenarioId": "scenario.login",
        "proofMode": proof_mode,
        "releaseReady": False,
    }
    if status_only:
        payload["status"] = execution_status
    else:
        payload["executionStatus"] = execution_status
    return write_json(
        root / "run-result" / "result.json",
        payload,
    ).parent


def test_fixture_reviewed_scenario_passes_fixture_ci(tmp_path: Path) -> None:
    root, scenario, locators, runtime, fixture, output_dir = arrange_root(tmp_path)

    assert run_release_gate(root, scenario, locators, runtime, fixture, output_dir) == 0

    result = read_json(output_dir / "release-gate-result.json")
    assert result["proofMode"] == "fixture"
    assert result["releaseReady"] is False


def test_fixture_latest_run_result_passes_fixture_ci(tmp_path: Path) -> None:
    root, scenario, locators, runtime, fixture, output_dir = arrange_root(tmp_path)
    run_dir = fixture_run_result(root)

    assert run_release_gate(
        root,
        scenario,
        locators,
        runtime,
        fixture,
        output_dir,
        "--latest-run-dir",
        str(run_dir.relative_to(root)),
    ) == 0

    result = read_json(output_dir / "release-gate-result.json")
    assert result["proofMode"] == "fixture"
    assert result["runId"] == "run-fixture"


def test_fixture_latest_native_run_result_status_passes_fixture_ci(tmp_path: Path) -> None:
    root, scenario, locators, runtime, fixture, output_dir = arrange_root(tmp_path)
    run_dir = fixture_run_result(root, status_only=True)

    assert run_release_gate(
        root,
        scenario,
        locators,
        runtime,
        fixture,
        output_dir,
        "--latest-run-dir",
        str(run_dir.relative_to(root)),
    ) == 0

    result = read_json(output_dir / "release-gate-result.json")
    assert result["proofMode"] == "fixture"
    assert result["runId"] == "run-fixture"


def test_fixture_latest_failed_run_result_is_rejected(tmp_path: Path) -> None:
    root, scenario, locators, runtime, fixture, output_dir = arrange_root(tmp_path)
    run_dir = fixture_run_result(root, execution_status="failed")

    assert run_release_gate(
        root,
        scenario,
        locators,
        runtime,
        fixture,
        output_dir,
        "--latest-run-dir",
        str(run_dir.relative_to(root)),
    ) == 2


def test_fixture_reviewed_scenario_fails_require_live(tmp_path: Path) -> None:
    root, scenario, locators, runtime, fixture, output_dir = arrange_root(tmp_path)

    assert run_release_gate(root, scenario, locators, runtime, fixture, output_dir, "--require-live") == 2


def test_require_live_failure_overwrites_stale_success_result(tmp_path: Path) -> None:
    root, scenario, locators, runtime, fixture, output_dir = arrange_root(tmp_path)
    live_record = live_success_record(root, scenario, locators)
    assert run_release_gate(
        root,
        scenario,
        locators,
        runtime,
        fixture,
        output_dir,
        "--require-live",
        "--live-success-record",
        str(live_record.relative_to(root)),
    ) == 0
    stale = read_json(output_dir / "release-gate-result.json")
    assert stale["releaseReady"] is True

    run_dir = fixture_run_result(root)

    assert run_release_gate(
        root,
        scenario,
        locators,
        runtime,
        fixture,
        output_dir,
        "--require-live",
        "--latest-run-dir",
        str(run_dir.relative_to(root)),
    ) == 2

    result = read_json(output_dir / "release-gate-result.json")
    assert result["releaseReady"] is False
    assert result["proofMode"] == "fixture"
    assert result["executionStatus"] == "failed"


def test_live_record_validation_failure_overwrites_stale_success_result(tmp_path: Path) -> None:
    root, scenario, locators, runtime, fixture, output_dir = arrange_root(tmp_path)
    live_record = live_success_record(root, scenario, locators)
    assert run_release_gate(
        root,
        scenario,
        locators,
        runtime,
        fixture,
        output_dir,
        "--require-live",
        "--live-success-record",
        str(live_record.relative_to(root)),
    ) == 0
    stale = read_json(output_dir / "release-gate-result.json")
    assert stale["releaseReady"] is True

    record = read_json(live_record)
    record["scenarioHash"] = "sha256:wrong"
    write_json(live_record, record)

    assert run_release_gate(
        root,
        scenario,
        locators,
        runtime,
        fixture,
        output_dir,
        "--require-live",
        "--live-success-record",
        str(live_record.relative_to(root)),
    ) == 2

    result = read_json(output_dir / "release-gate-result.json")
    assert result["releaseReady"] is False
    assert result["proofMode"] == "live"
    assert result["executionStatus"] == "failed"


def test_live_success_record_passes_require_live(tmp_path: Path) -> None:
    root, scenario, locators, runtime, fixture, output_dir = arrange_root(tmp_path)
    live_record = live_success_record(root, scenario, locators)

    assert run_release_gate(
        root,
        scenario,
        locators,
        runtime,
        fixture,
        output_dir,
        "--require-live",
        "--live-success-record",
        str(live_record.relative_to(root)),
    ) == 0

    result = read_json(output_dir / "release-gate-result.json")
    assert result["proofMode"] == "live"
    assert result["releaseReady"] is True


def test_release_gate_requires_live_record_for_release_ready(tmp_path: Path) -> None:
    root, scenario, locators, runtime, fixture, output_dir = arrange_root(tmp_path)

    assert run_release_gate(root, scenario, locators, runtime, fixture, output_dir) == 0

    fixture_result = read_json(output_dir / "release-gate-result.json")
    assert fixture_result["proofMode"] == "fixture"
    assert fixture_result["releaseReady"] is False

    live_record = live_success_record(root, scenario, locators)
    assert run_release_gate(
        root,
        scenario,
        locators,
        runtime,
        fixture,
        output_dir,
        "--require-live",
        "--live-success-record",
        str(live_record.relative_to(root)),
    ) == 0

    live_result = read_json(output_dir / "release-gate-result.json")
    assert live_result["proofMode"] == "live"
    assert live_result["executionStatus"] == "passed"
    assert live_result["releaseReady"] is True


def test_live_success_record_must_have_passed_execution_status(tmp_path: Path) -> None:
    root, scenario, locators, runtime, fixture, output_dir = arrange_root(tmp_path)
    live_record = live_success_record(root, scenario, locators)
    record = read_json(live_record)
    record["executionStatus"] = "failed"
    write_json(live_record, record)

    assert run_release_gate(
        root,
        scenario,
        locators,
        runtime,
        fixture,
        output_dir,
        "--require-live",
        "--live-success-record",
        str(live_record.relative_to(root)),
    ) == 2


def test_live_success_record_requires_explicit_execution_status(tmp_path: Path) -> None:
    root, scenario, locators, runtime, fixture, output_dir = arrange_root(tmp_path)
    live_record = live_success_record(root, scenario, locators)
    record = read_json(live_record)
    record.pop("executionStatus")
    record["status"] = "passed"
    write_json(live_record, record)

    assert run_release_gate(
        root,
        scenario,
        locators,
        runtime,
        fixture,
        output_dir,
        "--require-live",
        "--live-success-record",
        str(live_record.relative_to(root)),
    ) == 2


def test_live_success_record_must_match_scenario_hash(tmp_path: Path) -> None:
    root, scenario, locators, runtime, fixture, output_dir = arrange_root(tmp_path)
    live_record = live_success_record(root, scenario, locators, scenario_hash="sha256:wrong")

    assert run_release_gate(
        root,
        scenario,
        locators,
        runtime,
        fixture,
        output_dir,
        "--require-live",
        "--live-success-record",
        str(live_record.relative_to(root)),
    ) == 2


def test_live_success_record_must_match_locator_hash(tmp_path: Path) -> None:
    root, scenario, locators, runtime, fixture, output_dir = arrange_root(tmp_path)
    live_record = live_success_record(root, scenario, locators, locator_hash="sha256:wrong")

    assert run_release_gate(
        root,
        scenario,
        locators,
        runtime,
        fixture,
        output_dir,
        "--require-live",
        "--live-success-record",
        str(live_record.relative_to(root)),
    ) == 2
