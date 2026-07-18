from __future__ import annotations

import hashlib
import json
import os
from copy import deepcopy
from pathlib import Path

import pytest
import yaml

from rvr_v3.cli import main


def read_json(path: Path) -> dict[str, object]:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, payload: dict[str, object]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return path


def write_yaml(path: Path, payload: dict[str, object]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(payload, sort_keys=True), encoding="utf-8")
    return path


def reviewed_stamp() -> dict[str, object]:
    return {
        "state": "reviewed",
        "reviewer": "task-7-test",
        "reviewStamp": {
            "reviewedAt": "2026-07-06T00:00:00Z",
            "hash": "reviewed-hash",
        },
    }


def bind_review_stamp(
    scenario: dict[str, object],
    locators: dict[str, object],
) -> dict[str, object]:
    bound = deepcopy(scenario)
    metadata = bound.get("metadata")
    if not isinstance(metadata, dict):
        return bound
    review = metadata.get("review")
    if not isinstance(review, dict) or review.get("state") != "reviewed":
        return bound

    stamp = {
        **review.get("reviewStamp", {}),
        "reviewedAt": "2026-07-06T00:00:00Z",
        "scenarioHash": canonical_digest(scenario_hash_payload(bound)),
        "locatorHash": canonical_digest(locators),
    }
    metadata["review"] = {**review, "reviewStamp": stamp}
    return bound


def scenario_hash_payload(scenario: dict[str, object]) -> dict[str, object]:
    payload = deepcopy(scenario)
    metadata = payload.get("metadata")
    if isinstance(metadata, dict):
        review = metadata.get("review")
        if isinstance(review, dict):
            metadata["review"] = {key: value for key, value in review.items() if key != "reviewStamp"}
    return payload


def canonical_digest(value: object) -> str:
    canonical = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return f"sha256:{hashlib.sha256(canonical.encode('utf-8')).hexdigest()}"


def generated_review() -> dict[str, object]:
    return {"state": "generated", "reviewer": "generator"}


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
                    "name": "owned-record",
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
                    "role": "button",
                    "name": "Submit",
                    "page": "page.login",
                    "visible": True,
                    "enabled": True,
                    "bounds": {"x": 10, "y": 70, "width": 100, "height": 30},
                    "onClick": {"state": {"currentPage": "page.home"}},
                },
                {
                    "testId": "profile.country",
                    "role": "combobox",
                    "page": "page.login",
                    "visible": True,
                    "enabled": True,
                    "bounds": {"x": 10, "y": 110, "width": 160, "height": 30},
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


def locator_payload(*, locator_review: dict[str, object] | None = None) -> dict[str, object]:
    review = locator_review or reviewed_stamp()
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
            "profile.country": {
                "bridge": {
                    "testId": "profile.country",
                    "page": "page.login",
                    "role": "combobox",
                    "sensitive": False,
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
        "secrets": {"LOGIN_PASSWORD": {"env": "RVR_TEST_LOGIN_PASSWORD"}},
        "evidence": {"mode": "redacted-summary"},
    }


def scenario_payload(
    *,
    review: dict[str, object] | None = None,
    steps: list[dict[str, object]] | None = None,
    cleanup: list[dict[str, object]] | None = None,
    test_data: dict[str, object] | None = None,
) -> dict[str, object]:
    payload: dict[str, object] = {
        "apiVersion": "runtime-validation-runner-v3/v1",
        "kind": "Scenario",
        "metadata": {"id": "scenario.login", "review": review or reviewed_stamp()},
        "steps": steps
        if steps is not None
        else [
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
    if cleanup is not None:
        payload["cleanup"] = cleanup
    if test_data is not None:
        payload["testData"] = test_data
    return payload


def arrange_root(
    tmp_path: Path,
    *,
    scenario: dict[str, object] | None = None,
    locators: dict[str, object] | None = None,
    fixture: dict[str, object] | None = None,
) -> tuple[Path, Path, Path, Path, Path]:
    root = tmp_path / "automation"
    locator_doc = locators or locator_payload()
    scenario_doc = bind_review_stamp(scenario or scenario_payload(), locator_doc)
    scenario_path = write_yaml(root / "scenario.yaml", scenario_doc)
    locators_path = write_yaml(root / "locators.yaml", locator_doc)
    runtime_path = write_yaml(root / "runtime.yaml", runtime_payload())
    fixture_path = write_json(root / "fixture.json", fixture or fixture_payload())
    output_dir = root / "build" / "rvr-v3"
    return root, scenario_path, locators_path, runtime_path, fixture_path, output_dir


def latest_run(output_dir: Path) -> Path:
    runs = sorted(path for path in output_dir.iterdir() if path.is_dir())
    assert runs
    return runs[-1]


def run_explore(root: Path, locators: Path, fixture: Path, output_dir: Path, *, goal: str) -> int:
    return main(
        [
            "explore",
            "--automation-root",
            str(root),
            "--goal",
            goal,
            "--locators",
            str(locators.relative_to(root)),
            "--fixture",
            str(fixture.relative_to(root)),
            "--output-dir",
            str(output_dir.relative_to(root)),
        ]
    )


def run_scenario(
    root: Path,
    scenario: Path,
    locators: Path,
    runtime: Path,
    fixture: Path,
    output_dir: Path,
    *,
    proof_mode: str = "fixture",
    allow_generated_fixture: bool = False,
) -> int:
    try:
        args = [
                "run",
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
                "--proof-mode",
                proof_mode,
            ]
        if allow_generated_fixture:
            args.append("--allow-generated-fixture")
        return main(args)
    except SystemExit as error:
        return int(error.code) if isinstance(error.code, int) else 1


def run_scenario_direct(
    root: Path,
    scenario: Path,
    locators: Path,
    runtime: Path,
    fixture: Path,
    output_dir: Path,
    *,
    proof_mode: str = "fixture",
) -> int:
    from rvr_v3.runner import print_runner_error, run

    try:
        run(
            automation_root=root,
            scenario=scenario.relative_to(root),
            locators=locators.relative_to(root),
            runtime_config=runtime.relative_to(root),
            fixture=fixture.relative_to(root),
            output_dir=output_dir.relative_to(root),
            proof_mode=proof_mode,
        )
    except Exception as error:
        return print_runner_error(error, as_json=False, command="run")
    return 0


def test_explore_executes_one_planned_step_at_a_time(tmp_path: Path) -> None:
    root, _scenario, locators, _runtime, fixture, output_dir = arrange_root(tmp_path)

    assert run_explore(root, locators, fixture, output_dir, goal="focus username") == 0

    trace = read_json(latest_run(output_dir) / "trace.json")
    assert [entry["action"] for entry in trace["entries"]] == ["observe", "focus", "observe", "wait"]
    assert trace["entries"][1]["action"] == "focus"
    assert trace["entries"][1]["target"] == "login.username"
    assert trace["entries"][1]["reason"] == "Focus username input before login entry."
    assert trace["entries"][1]["postcondition"] == {
        "target": "login.username",
        "property": "focused",
        "equals": True,
    }
    assert trace["entries"][-1]["condition"]["property"] == "focused"


def test_explore_stops_on_ambiguous_next_action(tmp_path: Path) -> None:
    root, _scenario, locators, _runtime, fixture, output_dir = arrange_root(tmp_path)

    assert run_explore(root, locators, fixture, output_dir, goal="click whatever") == 2
    assert not output_dir.exists()


def test_explore_writes_generated_trace(tmp_path: Path) -> None:
    root, _scenario, locators, _runtime, fixture, output_dir = arrange_root(tmp_path)

    assert run_explore(root, locators, fixture, output_dir, goal="focus username") == 0

    run_dir = latest_run(output_dir)
    trace = read_json(run_dir / "trace.json")
    summary = read_json(run_dir / "summary.json")
    assert trace["scenarioId"] == "generated:focus username"
    assert trace["proofMode"] == "fixture"
    assert trace["status"] == "passed"
    assert summary["status"] == "passed"
    assert (run_dir / "sanitized" / "state.json").is_file()


def test_explore_redacts_secret_like_observed_target_values_from_success_evidence(
    tmp_path: Path,
) -> None:
    fixture = fixture_payload()
    elements = fixture["tree"]["elements"]  # type: ignore[index]
    elements[0] = {
        **elements[0],
        "role": "password",
        "sensitive": True,
        "secretRef": "LOGIN_PASSWORD",
        "value": "actual-password-token",
        "text": "actual-password-text",
    }  # type: ignore[index]
    locators = locator_payload()
    locators["locators"]["login.username"]["bridge"] = {  # type: ignore[index]
        "testId": "login.username",
        "page": "page.login",
        "role": "password",
        "sensitive": True,
        "review": reviewed_stamp(),
    }
    root, _scenario, locators, _runtime, fixture_path, output_dir = arrange_root(
        tmp_path,
        locators=locators,
        fixture=fixture,
    )

    assert run_explore(root, locators, fixture_path, output_dir, goal="focus username") == 0

    run_dir = latest_run(output_dir)
    state_text = (run_dir / "sanitized" / "state.json").read_text(encoding="utf-8")
    trace_text = (run_dir / "trace.json").read_text(encoding="utf-8")
    assert "actual-password-token" not in state_text
    assert "actual-password-token" not in trace_text
    assert "actual-password-text" not in state_text
    assert "actual-password-text" not in trace_text


def test_explore_redacts_unmarked_observed_target_value_text_from_success_evidence(
    tmp_path: Path,
) -> None:
    fixture = fixture_payload()
    elements = fixture["tree"]["elements"]  # type: ignore[index]
    elements[0] = {
        **elements[0],
        "value": "actual-raw-secret-token",
        "text": "actual-raw-secret-text",
    }  # type: ignore[index]
    root, _scenario, locators, _runtime, fixture_path, output_dir = arrange_root(
        tmp_path,
        fixture=fixture,
    )

    assert run_explore(root, locators, fixture_path, output_dir, goal="focus username") == 0

    run_dir = latest_run(output_dir)
    state = read_json(run_dir / "sanitized" / "state.json")
    trace = read_json(run_dir / "trace.json")
    state_text = (run_dir / "sanitized" / "state.json").read_text(encoding="utf-8")
    trace_text = (run_dir / "trace.json").read_text(encoding="utf-8")
    assert "actual-raw-secret-token" not in state_text
    assert "actual-raw-secret-token" not in trace_text
    assert "actual-raw-secret-text" not in state_text
    assert "actual-raw-secret-text" not in trace_text
    assert state["targets"]["login.username"]["focused"] is True
    assert state["targets"]["login.username"]["enabled"] is True
    assert state["targets"]["login.username"]["visible"] is True
    observed_entries = [entry for entry in trace["entries"] if entry["action"] == "observe"]
    assert observed_entries[-1]["state"]["targets"]["login.username"]["focused"] is True
    assert observed_entries[-1]["state"]["targets"]["login.username"]["enabled"] is True
    assert observed_entries[-1]["state"]["targets"]["login.username"]["visible"] is True


def test_explore_fails_when_focus_postcondition_not_observed(tmp_path: Path) -> None:
    fixture = fixture_payload()
    elements = fixture["tree"]["elements"]  # type: ignore[index]
    elements[0] = {
        **elements[0],
        "onFocus": {"state": {"focusedTarget": "login.username"}},
    }  # type: ignore[index]
    root, _scenario, locators, _runtime, fixture_path, output_dir = arrange_root(
        tmp_path,
        fixture=fixture,
    )

    assert run_explore(root, locators, fixture_path, output_dir, goal="focus username") == 1
    assert not output_dir.exists()


def test_explore_fails_when_focus_postcondition_observes_false_focused(tmp_path: Path) -> None:
    fixture = fixture_payload()
    elements = fixture["tree"]["elements"]  # type: ignore[index]
    elements[0] = {
        **elements[0],
        "onFocus": {
            "state": {"focusedTarget": "login.username"},
            "properties": {"focused": False},
        },
    }  # type: ignore[index]
    root, _scenario, locators, _runtime, fixture_path, output_dir = arrange_root(
        tmp_path,
        fixture=fixture,
    )

    assert run_explore(root, locators, fixture_path, output_dir, goal="focus username") == 1
    assert not output_dir.exists()


def test_run_requires_reviewed_scenario(tmp_path: Path) -> None:
    root, scenario, locators, runtime, fixture, output_dir = arrange_root(
        tmp_path,
        scenario=scenario_payload(review=generated_review()),
    )

    assert run_scenario(root, scenario, locators, runtime, fixture, output_dir) == 2
    assert not output_dir.exists()


def test_run_allows_generated_scenario_for_fixture_trace_only(tmp_path: Path) -> None:
    root, scenario, locators, runtime, fixture, output_dir = arrange_root(
        tmp_path,
        scenario=scenario_payload(review=generated_review()),
    )

    assert run_scenario(
        root,
        scenario,
        locators,
        runtime,
        fixture,
        output_dir,
        allow_generated_fixture=True,
    ) == 0

    result = read_json(latest_run(output_dir) / "result.json")
    assert result["proofMode"] == "fixture"
    assert result["releaseReady"] is False


def test_run_executes_reviewed_scenario_steps(tmp_path: Path) -> None:
    root, scenario, locators, runtime, fixture, output_dir = arrange_root(tmp_path)

    assert run_scenario(root, scenario, locators, runtime, fixture, output_dir) == 0

    trace = read_json(latest_run(output_dir) / "trace.json")
    assert trace["status"] == "passed"
    assert [entry["action"] for entry in trace["entries"]] == ["focus", "wait", "click", "wait"]
    assert trace["entries"][0]["action"] == "focus"
    assert trace["entries"][0]["target"] == "login.username"
    assert trace["entries"][0]["postcondition"] == {
        "target": "login.username",
        "property": "focused",
        "equals": True,
    }
    assert trace["entries"][2]["action"] == "click"
    assert trace["entries"][2]["target"] == "login.submit"
    assert trace["entries"][2]["postcondition"] == {
        "target": "page.home",
        "property": "visible",
        "equals": True,
    }


def test_run_executes_explicit_wait_step_for_the_next_action_target(tmp_path: Path) -> None:
    fixture = fixture_payload()
    elements = fixture["tree"]["elements"]  # type: ignore[index]
    elements[1] = {
        **elements[1],
        "onClick": {
            "effects": [
                {
                    "target": {"testId": "profile.country", "role": "combobox", "page": "page.login"},
                    "set": {"enabled": True},
                }
            ]
        },
    }  # type: ignore[index]
    elements[2] = {**elements[2], "enabled": False}  # type: ignore[index]
    scenario = scenario_payload(
        steps=[
            {
                "action": "click",
                "target": "login.submit",
                "postcondition": {
                    "target": "login.submit",
                    "property": "visible",
                    "equals": True,
                },
            },
            {
                "action": "wait",
                "target": "profile.country",
                "property": "enabled",
                "equals": True,
            },
        ]
    )
    root, scenario_path, locators, runtime, fixture_path, output_dir = arrange_root(
        tmp_path,
        scenario=scenario,
        fixture=fixture,
    )

    assert run_scenario(root, scenario_path, locators, runtime, fixture_path, output_dir) == 0

    trace = read_json(latest_run(output_dir) / "trace.json")
    assert trace["entries"][-1] == {
        "action": "wait",
        "condition": {
            "target": {"testId": "profile.country", "page": "page.login", "role": "combobox"},
            "property": "enabled",
            "equals": True,
        },
    }


def test_run_ensure_skips_toggle_click_when_condition_is_already_satisfied(tmp_path: Path) -> None:
    fixture = fixture_payload()
    fixture["state"]["currentPage"] = "page.home"  # type: ignore[index]
    fixture["tree"]["page"] = "page.home"  # type: ignore[index]
    fixture["tree"]["elements"][3] = {  # type: ignore[index]
        **fixture["tree"]["elements"][3],  # type: ignore[index]
        "page": "page.home",
    }
    scenario = scenario_payload(
        steps=[
            {
                "action": "ensure",
                "target": "page.home",
                "property": "visible",
                "equals": True,
                "whenFalse": {"action": "click", "target": "login.submit"},
            }
        ]
    )
    root, scenario_path, locators, runtime, fixture_path, output_dir = arrange_root(
        tmp_path,
        scenario=scenario,
        fixture=fixture,
    )

    assert run_scenario(root, scenario_path, locators, runtime, fixture_path, output_dir) == 0

    trace = read_json(latest_run(output_dir) / "trace.json")
    assert trace["entries"] == [
        {
            "action": "ensure",
            "condition": {"target": "page.home", "property": "visible", "equals": True},
            "satisfied": True,
        }
    ]


def test_run_ensure_clicks_once_when_condition_is_not_satisfied(tmp_path: Path) -> None:
    scenario = scenario_payload(
        steps=[
            {
                "action": "ensure",
                "target": "page.home",
                "property": "visible",
                "equals": True,
                "whenFalse": {"action": "click", "target": "login.submit"},
            }
        ]
    )
    root, scenario_path, locators, runtime, fixture_path, output_dir = arrange_root(tmp_path, scenario=scenario)

    assert run_scenario(root, scenario_path, locators, runtime, fixture_path, output_dir) == 0

    trace = read_json(latest_run(output_dir) / "trace.json")
    assert [entry["action"] for entry in trace["entries"]] == ["ensure", "click", "wait"]
    assert trace["entries"][0]["satisfied"] is False
    assert trace["entries"][1]["target"] == "login.submit"


def test_run_uses_fixture_backend_for_cross_target_postcondition(tmp_path: Path) -> None:
    fixture = fixture_payload()
    elements = fixture["tree"]["elements"]  # type: ignore[index]
    elements[1] = {
        **elements[1],
        "onClick": {
            "effects": [
                {
                    "target": {"testId": "login.username", "role": "input", "page": "page.login"},
                    "set": {"visible": False},
                }
            ]
        },
    }  # type: ignore[index]
    scenario = scenario_payload(
        steps=[
            {
                "action": "click",
                "target": "login.submit",
                "postcondition": {
                    "target": "login.username",
                    "property": "visible",
                    "equals": False,
                },
            }
        ]
    )
    root, scenario_path, locators, runtime, fixture_path, output_dir = arrange_root(
        tmp_path,
        scenario=scenario,
        fixture=fixture,
    )

    assert run_scenario(root, scenario_path, locators, runtime, fixture_path, output_dir) == 0


def test_run_fails_when_step_postcondition_not_observed(tmp_path: Path) -> None:
    fixture = fixture_payload()
    elements = fixture["tree"]["elements"]  # type: ignore[index]
    elements[0] = {
        **elements[0],
        "onFocus": {"state": {"focusedTarget": "login.username"}},
    }  # type: ignore[index]
    root, scenario, locators, runtime, fixture_path, output_dir = arrange_root(
        tmp_path,
        fixture=fixture,
    )

    assert run_scenario(root, scenario, locators, runtime, fixture_path, output_dir) == 1
    assert not output_dir.exists()


def test_run_click_postcondition_requires_current_page_transition(tmp_path: Path) -> None:
    fixture = fixture_payload()
    elements = fixture["tree"]["elements"]  # type: ignore[index]
    elements[1] = {
        key: value
        for key, value in elements[1].items()  # type: ignore[index]
        if key != "onClick"
    }
    scenario = scenario_payload(
        steps=[
            {
                "action": "click",
                "target": "login.submit",
                "postcondition": {
                    "target": "page.home",
                    "property": "visible",
                    "equals": True,
                },
            }
        ],
    )
    root, scenario_path, locators, runtime, fixture_path, output_dir = arrange_root(
        tmp_path,
        scenario=scenario,
        fixture=fixture,
    )

    assert run_scenario(root, scenario_path, locators, runtime, fixture_path, output_dir) == 1
    assert not output_dir.exists()


def test_run_executes_cleanup_for_owned_write_scenario(tmp_path: Path) -> None:
    root, scenario, locators, runtime, fixture, output_dir = arrange_root(
        tmp_path,
        scenario=scenario_payload(
            steps=[
                {
                    "action": "click",
                    "target": "login.submit",
                    "writes": True,
                    "postcondition": {
                        "target": "page.home",
                        "property": "visible",
                        "equals": True,
                    },
                }
            ],
            cleanup=[
                {
                    "action": "delete_if_exists",
                    "target": "login.username",
                    "match": {"name": "owned-record"},
                    "notFoundOk": True,
                    "postCleanupAssertion": {
                        "target": "page.home",
                        "property": "visible",
                        "equals": True,
                    },
                }
            ],
            test_data={"ownership": {"prefix": "owned-"}},
        ),
    )

    assert run_scenario(root, scenario, locators, runtime, fixture, output_dir) == 0

    trace = read_json(latest_run(output_dir) / "trace.json")
    cleanup_entries = [
        entry for entry in trace["entries"] if entry["action"] == "delete_if_exists"
    ]
    assert cleanup_entries == [
        {
            "action": "delete_if_exists",
            "target": "login.username",
            "match": {"name": "owned-record"},
            "notFoundOk": True,
            "notFound": True,
        }
    ]
    assert trace["entries"][-2] == cleanup_entries[0]
    assert trace["entries"][-1]["action"] == "wait"
    assert trace["entries"][-1]["condition"]["equals"] is True


def test_run_cleanup_hides_matched_target_and_persists_observed_state(tmp_path: Path) -> None:
    scenario = scenario_payload(
        steps=[],
        cleanup=[
            {
                "action": "delete_if_exists",
                "target": "login.username",
                "match": {"name": "owned-record"},
                "postCleanupAssertion": {
                    "target": "login.username",
                    "property": "visible",
                    "equals": False,
                },
            }
        ],
        test_data={"ownership": {"prefix": "owned-"}},
    )
    root, scenario_path, locators, runtime, fixture, output_dir = arrange_root(
        tmp_path,
        scenario=scenario,
    )

    assert run_scenario(root, scenario_path, locators, runtime, fixture, output_dir) == 0

    run_dir = latest_run(output_dir)
    trace = read_json(run_dir / "trace.json")
    state = read_json(run_dir / "sanitized" / "state.json")
    assert trace["entries"][-2] == {
        "action": "delete_if_exists",
        "target": "login.username",
        "match": {"name": "owned-record"},
    }
    assert trace["entries"][-1]["condition"]["equals"] is False
    assert state["targets"]["login.username"]["visible"] is False


def test_run_cleanup_match_mismatch_does_not_delete_and_fails_assertion(tmp_path: Path) -> None:
    fixture = fixture_payload()
    elements = fixture["tree"]["elements"]  # type: ignore[index]
    elements[0] = {**elements[0], "name": "owned-record"}  # type: ignore[index]
    scenario = scenario_payload(
        steps=[],
        cleanup=[
            {
                "action": "delete_if_exists",
                "target": "login.username",
                "match": {"name": "different-record"},
                "postCleanupAssertion": {
                    "target": "login.username",
                    "property": "visible",
                    "equals": False,
                },
            }
        ],
        test_data={"ownership": {"prefix": "different-"}},
    )
    root, scenario_path, locators, runtime, fixture_path, output_dir = arrange_root(
        tmp_path,
        scenario=scenario,
        fixture=fixture,
    )

    assert run_scenario(root, scenario_path, locators, runtime, fixture_path, output_dir) == 1
    assert not output_dir.exists()


def test_run_cleanup_match_mismatch_with_not_found_ok_still_fails(tmp_path: Path) -> None:
    fixture = fixture_payload()
    elements = fixture["tree"]["elements"]  # type: ignore[index]
    elements[0] = {**elements[0], "name": "owned-record"}  # type: ignore[index]
    scenario = scenario_payload(
        steps=[],
        cleanup=[
            {
                "action": "delete_if_exists",
                "target": "login.username",
                "match": {"name": "different-record"},
                "notFoundOk": True,
                "postCleanupAssertion": {
                    "target": "login.username",
                    "property": "visible",
                    "equals": False,
                },
            }
        ],
        test_data={"ownership": {"prefix": "different-"}},
    )
    root, scenario_path, locators, runtime, fixture_path, output_dir = arrange_root(
        tmp_path,
        scenario=scenario,
        fixture=fixture,
    )

    assert run_scenario(root, scenario_path, locators, runtime, fixture_path, output_dir) == 1
    assert not output_dir.exists()


def test_run_cleanup_uses_declared_transition_for_same_page_hidden_assertion(tmp_path: Path) -> None:
    fixture = fixture_payload()
    elements = fixture["tree"]["elements"]  # type: ignore[index]
    elements[0] = {
        **elements[0],
        "onDelete": {
            "properties": {"visible": False},
        },
    }  # type: ignore[index]
    scenario = scenario_payload(
        steps=[],
        cleanup=[
            {
                "action": "delete_if_exists",
                "target": "login.username",
                "match": {"name": "owned-record"},
                "postCleanupAssertion": {
                    "target": "login.username",
                    "property": "visible",
                    "equals": False,
                },
            }
        ],
        test_data={"ownership": {"prefix": "owned-"}},
    )
    root, scenario_path, locators, runtime, fixture_path, output_dir = arrange_root(
        tmp_path,
        scenario=scenario,
        fixture=fixture,
    )

    assert run_scenario(root, scenario_path, locators, runtime, fixture_path, output_dir) == 0


def test_run_cleanup_not_found_requires_success_alias(tmp_path: Path) -> None:
    scenario = scenario_payload(
        steps=[],
        cleanup=[
            {
                "action": "delete_if_exists",
                "target": "page.home",
                "match": {"name": "owned-record"},
                "reportsNotFoundAsSuccess": True,
                "postCleanupAssertion": {
                    "target": "page.home",
                    "property": "visible",
                    "equals": False,
                },
            }
        ],
        test_data={"ownership": {"prefix": "owned-"}},
    )
    root, scenario_path, locators, runtime, fixture, output_dir = arrange_root(
        tmp_path,
        scenario=scenario,
    )

    assert run_scenario(root, scenario_path, locators, runtime, fixture, output_dir) == 0

    trace = read_json(latest_run(output_dir) / "trace.json")
    assert trace["entries"][-2] == {
        "action": "delete_if_exists",
        "target": "page.home",
        "match": {"name": "owned-record"},
        "notFoundOk": True,
        "notFound": True,
    }
    assert trace["entries"][-1]["action"] == "wait"
    assert trace["entries"][-1]["condition"]["equals"] is False


def test_run_cleanup_not_found_ok_still_verifies_post_cleanup_assertion(tmp_path: Path) -> None:
    scenario = scenario_payload(
        steps=[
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
        cleanup=[
            {
                "action": "delete_if_exists",
                "target": "page.home",
                "match": {"name": "owned-record"},
                "notFoundOk": True,
                "postCleanupAssertion": {
                    "target": "login.username",
                    "property": "visible",
                    "equals": False,
                },
            }
        ],
        test_data={"ownership": {"prefix": "owned-"}},
    )
    root, scenario_path, locators, runtime, fixture, output_dir = arrange_root(
        tmp_path,
        scenario=scenario,
    )

    assert run_scenario(root, scenario_path, locators, runtime, fixture, output_dir) == 1
    assert not output_dir.exists()


def test_run_cleanup_not_found_without_success_alias_fails(tmp_path: Path) -> None:
    scenario = scenario_payload(
        steps=[],
        cleanup=[
            {
                "action": "delete_if_exists",
                "target": "page.home",
                "match": {"name": "owned-record"},
                "postCleanupAssertion": {
                    "target": "page.home",
                    "property": "visible",
                    "equals": False,
                },
            }
        ],
        test_data={"ownership": {"prefix": "owned-"}},
    )
    root, scenario_path, locators, runtime, fixture, output_dir = arrange_root(
        tmp_path,
        scenario=scenario,
    )

    assert run_scenario(root, scenario_path, locators, runtime, fixture, output_dir) == 1
    assert not output_dir.exists()


def test_run_cleanup_without_satisfied_post_cleanup_or_final_assertion_fails(tmp_path: Path) -> None:
    root, scenario, locators, runtime, fixture, output_dir = arrange_root(
        tmp_path,
        scenario=scenario_payload(
            steps=[
                {
                    "action": "click",
                    "target": "login.submit",
                    "writes": True,
                    "postcondition": {
                        "target": "page.home",
                        "property": "visible",
                        "equals": True,
                    },
                }
            ],
            cleanup=[
                {
                    "action": "delete_if_exists",
                    "target": "login.username",
                    "match": {"name": "owned-record"},
                    "notFoundOk": True,
                }
            ],
            test_data={"ownership": {"prefix": "owned-"}},
        ),
    )

    assert run_scenario(root, scenario, locators, runtime, fixture, output_dir) == 1
    assert not output_dir.exists()


def test_run_final_assertion_is_evaluated_against_fixture(tmp_path: Path) -> None:
    fixture = fixture_payload()
    elements = fixture["tree"]["elements"]  # type: ignore[index]
    page_home = next(element for element in elements if element["testId"] == "page.home")  # type: ignore[index]
    page_home["visible"] = False  # type: ignore[index]
    scenario = scenario_payload(
        steps=[
            {
                "action": "click",
                "target": "login.submit",
                "postcondition": {
                    "target": "page.home",
                    "property": "enabled",
                    "equals": True,
                },
            }
        ],
    )
    scenario["assertions"] = [
        {
            "finalState": True,
            "target": "page.home",
            "property": "visible",
            "equals": True,
        }
    ]
    root, scenario_path, locators, runtime, fixture_path, output_dir = arrange_root(
        tmp_path,
        scenario=scenario,
        fixture=fixture,
    )

    assert run_scenario(root, scenario_path, locators, runtime, fixture_path, output_dir) == 1
    assert not output_dir.exists()


def test_run_writes_result_json_with_release_ready_false_for_fixture(tmp_path: Path) -> None:
    root, scenario, locators, runtime, fixture, output_dir = arrange_root(tmp_path)

    assert run_scenario(root, scenario, locators, runtime, fixture, output_dir) == 0

    result = read_json(latest_run(output_dir) / "result.json")
    assert result["kind"] == "RunResult"
    assert result["scenarioId"] == "scenario.login"
    assert result["status"] == "passed"
    assert result["proofMode"] == "fixture"
    assert result["releaseReady"] is False


def test_run_executes_fixture_type_and_select_steps_with_values(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("RVR_TEST_LOGIN_PASSWORD", "raw-password-value")
    locators = locator_payload()
    locators["locators"]["login.username"]["bridge"]["sensitive"] = True  # type: ignore[index]
    scenario = scenario_payload(
        steps=[
            {
                "action": "type",
                "target": "login.username",
                "value": {"secretRef": "LOGIN_PASSWORD"},
                "postcondition": {
                    "target": "login.username",
                    "property": "focused",
                    "equals": None,
                },
            },
            {
                "action": "select",
                "target": "profile.country",
                "value": "CN",
                "postcondition": {
                    "target": "profile.country",
                    "property": "value",
                    "equals": "CN",
                },
            },
        ],
        test_data={"ownership": {"prefix": "rvr-v3-"}},
    )
    scenario["finalStateAssertions"] = [
        {"target": "profile.country", "property": "value", "equals": "CN"}
    ]
    root, scenario_path, locators_path, runtime, fixture, output_dir = arrange_root(
        tmp_path,
        scenario=scenario,
        locators=locators,
    )

    assert run_scenario(root, scenario_path, locators_path, runtime, fixture, output_dir) == 0

    trace_text = (latest_run(output_dir) / "trace.json").read_text(encoding="utf-8")
    assert "raw-password-value" not in trace_text
    trace = json.loads(trace_text)
    assert trace["entries"][0] == {
        "action": "type",
        "postcondition": {
            "equals": None,
            "property": "focused",
            "target": "login.username",
        },
        "secret": True,
        "secretRef": "LOGIN_PASSWORD",
        "target": "login.username",
        "value": "[REDACTED_SECRET]",
    }
    assert trace["entries"][2] == {
        "action": "select",
        "postcondition": {
            "equals": "CN",
            "property": "value",
            "target": "profile.country",
        },
        "target": "profile.country",
        "value": "CN",
    }


def test_run_loads_secret_refs_from_runtime_env_file(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("RVR_TEST_LOGIN_PASSWORD", raising=False)
    scenario = scenario_payload(
        steps=[
            {
                "action": "type",
                "target": "login.username",
                "value": {"secretRef": "LOGIN_PASSWORD"},
                "postcondition": {
                    "target": "login.username",
                    "property": "visible",
                    "equals": True,
                },
            }
        ],
    )
    root, scenario_path, locators_path, runtime, fixture, output_dir = arrange_root(
        tmp_path,
        scenario=scenario,
    )
    runtime.write_text(
        """
apiVersion: runtime-validation-runner-v3/v1
kind: RuntimeConfig
metadata:
  env: test
envFile: .env
secrets:
  LOGIN_PASSWORD:
    env: RVR_TEST_LOGIN_PASSWORD
evidence:
  mode: redacted-summary
""",
        encoding="utf-8",
    )
    (root / ".env").write_text("RVR_TEST_LOGIN_PASSWORD=env-file-password\n", encoding="utf-8")

    assert run_scenario(root, scenario_path, locators_path, runtime, fixture, output_dir) == 0

    trace_text = (latest_run(output_dir) / "trace.json").read_text(encoding="utf-8")
    assert "env-file-password" not in trace_text
    assert "LOGIN_PASSWORD" in trace_text
    assert "RVR_TEST_LOGIN_PASSWORD" not in os.environ


def test_run_rejects_live_proof_mode_before_creating_output(tmp_path: Path) -> None:
    root, scenario, locators, runtime, fixture, output_dir = arrange_root(tmp_path)

    assert run_scenario_direct(
        root,
        scenario,
        locators,
        runtime,
        fixture,
        output_dir,
        proof_mode="live",
    ) == 2
    assert not output_dir.exists()


def test_run_help_advertises_fixture_and_live_proof_modes(capsys) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(SystemExit) as exc_info:
        main(["run", "--help"])

    assert exc_info.value.code == 0
    output = capsys.readouterr().out
    assert "--proof-mode {fixture,live}" in output
    assert "--bridge-session-id" in output
    assert "--window-binding" in output


def trace_hash(path: Path) -> str:
    return f"sha256:{hashlib.sha256(path.read_bytes()).hexdigest()}"


def run_export(root: Path, trace: Path, output_dir: Path) -> int:
    try:
        return main(
            [
                "export",
                "--automation-root",
                str(root),
                "--trace",
                str(trace.relative_to(root)),
                "--output-dir",
                str(output_dir.relative_to(root)),
            ]
        )
    except SystemExit as error:
        return int(error.code) if isinstance(error.code, int) else 1


def run_export_args(args: list[str]) -> int:
    try:
        return main(args)
    except SystemExit as error:
        return int(error.code) if isinstance(error.code, int) else 1


def export_paths(output_dir: Path) -> tuple[Path, Path, Path]:
    return (
        output_dir / "generated-scenario.yaml",
        output_dir / "generated-locators.yaml",
        output_dir / "export-manifest.json",
    )


def write_export_trace(
    root: Path,
    *,
    entries: list[dict[str, object]] | None = None,
    artifact_hashes: dict[str, str] | None = None,
    proof_mode: str = "fixture",
    scenario_id: str = "generated:focus username",
    status: str = "passed",
) -> Path:
    run_dir = root / "build" / "rvr-v3" / "run-for-export"
    hashes = artifact_hashes or {"sanitized/state.json": "sha256:sanitized-state"}
    for artifact_path in hashes:
        artifact = run_dir / artifact_path
        artifact.parent.mkdir(parents=True, exist_ok=True)
        if not artifact.exists():
            artifact.write_text("sanitized-reference-only", encoding="utf-8")
    trace = {
        "apiVersion": "runtime-validation-runner-v3/v1",
        "kind": "ActionTrace",
        "runId": "run-for-export",
        "scenarioId": scenario_id,
        "status": status,
        "proofMode": proof_mode,
        "entries": entries
        if entries is not None
        else [
            {
                "action": "focus",
                "target": "login.username",
                "reason": "Focus username input before login entry.",
                "postcondition": {
                    "target": "login.username",
                    "property": "focused",
                    "equals": True,
                },
            },
            {
                "action": "wait",
                "condition": {
                    "target": "login.username",
                    "property": "focused",
                    "equals": True,
                },
            },
        ],
        "artifactHashes": hashes,
    }
    return write_json(run_dir / "trace.json", trace)


def test_export_preserves_action_reason_and_postcondition(tmp_path: Path) -> None:
    root = tmp_path / "automation"
    trace = write_export_trace(root)
    output_dir = root / "generated"

    assert run_export(root, trace, output_dir) == 0

    scenario_path, _locators_path, _manifest_path = export_paths(output_dir)
    scenario = yaml.safe_load(scenario_path.read_text(encoding="utf-8"))
    assert scenario["steps"] == [
        {
            "action": "focus",
            "target": "login.username",
            "reason": "Focus username input before login entry.",
            "postcondition": {
                "target": "login.username",
                "property": "focused",
                "equals": True,
            },
        }
    ]


def test_export_consumes_explore_trace_with_logical_postcondition(tmp_path: Path) -> None:
    root, _scenario, locators, _runtime, fixture, output_dir = arrange_root(tmp_path)
    export_dir = root / "generated"

    assert run_explore(root, locators, fixture, output_dir, goal="focus username") == 0
    trace = latest_run(output_dir) / "trace.json"

    assert run_export(root, trace, export_dir) == 0

    scenario_path, locators_path, _manifest_path = export_paths(export_dir)
    scenario = yaml.safe_load(scenario_path.read_text(encoding="utf-8"))
    locators_doc = yaml.safe_load(locators_path.read_text(encoding="utf-8"))
    assert scenario["steps"] == [
        {
            "action": "focus",
            "target": "login.username",
            "reason": "Focus username input before login entry.",
            "postcondition": {
                "target": "login.username",
                "property": "focused",
                "equals": True,
            },
        }
    ]
    assert locators_doc["locators"]["login.username"]["bridge"]["testId"] == "login.username"


def test_export_writes_generated_scenario(tmp_path: Path) -> None:
    root = tmp_path / "automation"
    trace = write_export_trace(root)
    output_dir = root / "generated"

    assert run_export(root, trace, output_dir) == 0

    scenario_path, _locators_path, _manifest_path = export_paths(output_dir)
    scenario = yaml.safe_load(scenario_path.read_text(encoding="utf-8"))
    assert scenario["apiVersion"] == "runtime-validation-runner-v3/v1"
    assert scenario["kind"] == "Scenario"
    assert scenario["metadata"]["id"] == "generated:focus username"
    assert scenario["metadata"]["review"] == {"state": "generated", "reviewer": "generator"}
    assert scenario["metadata"]["proofMode"] == "fixture"
    assert scenario["metadata"]["traceHash"] == trace_hash(trace)


def test_export_writes_generated_locator_suggestions(tmp_path: Path) -> None:
    root = tmp_path / "automation"
    trace = write_export_trace(
        root,
        entries=[
            {"action": "click", "target": "login.submit"},
            {
                "action": "wait",
                "condition": {
                    "target": "page.home",
                    "property": "visible",
                    "equals": True,
                },
            },
        ],
    )
    output_dir = root / "generated"

    assert run_export(root, trace, output_dir) == 0

    _scenario_path, locators_path, _manifest_path = export_paths(output_dir)
    locators = yaml.safe_load(locators_path.read_text(encoding="utf-8"))
    assert locators["apiVersion"] == "runtime-validation-runner-v3/v1"
    assert locators["kind"] == "LocatorSet"
    assert locators["locators"]["login.submit"]["bridge"] == {
        "testId": "login.submit",
        "review": {"state": "generated", "reviewer": "generator"},
    }
    assert locators["locators"]["page.home"]["bridge"]["review"]["state"] == "generated"


def test_export_merges_locator_context_from_later_postcondition(tmp_path: Path) -> None:
    root = tmp_path / "automation"
    trace = write_export_trace(
        root,
        entries=[
            {"action": "type", "target": "login.username", "value": "fixture-user"},
            {
                "action": "wait",
                "condition": {
                    "target": "login.username",
                    "property": "visible",
                    "equals": True,
                    "role": "qquicktextinput",
                    "page": "page.login",
                },
            },
        ],
    )
    output_dir = root / "generated"

    assert run_export(root, trace, output_dir) == 0

    _scenario_path, locators_path, _manifest_path = export_paths(output_dir)
    locators = yaml.safe_load(locators_path.read_text(encoding="utf-8"))
    assert locators["locators"]["login.username"]["bridge"] == {
        "testId": "login.username",
        "role": "qquicktextinput",
        "page": "page.login",
        "review": {"state": "generated", "reviewer": "generator"},
    }


def test_export_references_restricted_evidence_without_embedding_raw_content(tmp_path: Path) -> None:
    root = tmp_path / "automation"
    restricted = root / "build" / "rvr-v3" / "run-for-export" / "restricted" / "tree.json"
    restricted.parent.mkdir(parents=True, exist_ok=True)
    restricted.write_text("raw-token-should-not-export", encoding="utf-8")
    trace = write_export_trace(
        root,
        artifact_hashes={
            "sanitized/state.json": "sha256:sanitized-state",
            "restricted/tree.json": "sha256:restricted-tree",
        },
    )
    (root / "build" / "rvr-v3" / "run-for-export" / "sanitized" / "state.json").unlink()
    restricted.unlink()
    output_dir = root / "generated"

    assert run_export(root, trace, output_dir) == 0

    scenario_path, locators_path, manifest_path = export_paths(output_dir)
    combined_export = "\n".join(
        path.read_text(encoding="utf-8")
        for path in (scenario_path, locators_path, manifest_path)
    )
    manifest = read_json(manifest_path)
    assert "raw-token-should-not-export" not in combined_export
    assert manifest["evidenceReferences"] == [
        {"path": "sanitized/state.json", "hash": "sha256:sanitized-state", "restricted": False},
        {"path": "restricted/tree.json", "hash": "sha256:restricted-tree", "restricted": True},
    ]


def test_export_preserves_proof_mode_and_trace_hash(tmp_path: Path) -> None:
    root = tmp_path / "automation"
    trace = write_export_trace(root, proof_mode="live")
    output_dir = root / "generated"

    assert run_export(root, trace, output_dir) == 0

    scenario_path, _locators_path, manifest_path = export_paths(output_dir)
    scenario = yaml.safe_load(scenario_path.read_text(encoding="utf-8"))
    manifest = read_json(manifest_path)
    expected_hash = trace_hash(trace)
    assert manifest["proofMode"] == "live"
    assert manifest["traceHash"] == expected_hash
    assert scenario["metadata"]["proofMode"] == "live"
    assert scenario["metadata"]["traceHash"] == expected_hash


def test_export_rejects_trace_path_outside_automation_root(tmp_path: Path) -> None:
    root = tmp_path / "automation"
    outside_trace = write_export_trace(tmp_path / "outside")

    assert run_export_args(
        [
            "export",
            "--automation-root",
            str(root),
            "--trace",
            str(outside_trace),
            "--output-dir",
            "generated",
        ]
    ) == 1


def test_export_rejects_failed_trace(tmp_path: Path) -> None:
    root = tmp_path / "automation"
    trace = write_export_trace(root, status="failed")

    assert run_export(root, trace, root / "generated") == 2
    assert not (root / "generated" / "generated-scenario.yaml").exists()


def test_export_rejects_run_trace_cleanup_actions(tmp_path: Path) -> None:
    root = tmp_path / "automation"
    trace = write_export_trace(
        root,
        scenario_id="generated:run replay",
        entries=[
            {"action": "click", "target": "login.submit"},
            {
                "action": "wait",
                "condition": {"target": "page.home", "property": "visible", "equals": True},
            },
            {"action": "delete_if_exists", "target": "login.username", "notFoundOk": True},
        ],
    )

    assert run_export(root, trace, root / "generated") == 2
    assert not (root / "generated" / "generated-scenario.yaml").exists()
