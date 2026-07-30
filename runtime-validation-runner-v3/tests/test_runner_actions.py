from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml

from rvr_v3.cli import build_parser
from rvr_v3.cli import main
from rvr_v3.runner import RunnerError, act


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


def write_text(path: Path, content: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return path


def runtime_payload() -> dict[str, object]:
    return {
        "apiVersion": "runtime-validation-runner-v3/v1",
        "kind": "RuntimeConfig",
        "metadata": {"env": "test"},
        "secrets": {
            "LOGIN_PASSWORD": {"env": "RVR_TEST_LOGIN_PASSWORD"},
        },
        "evidence": {"mode": "redacted-summary"},
    }


def fixture_payload() -> dict[str, object]:
    return {
        "apiVersion": "runtime-validation-runner-v3/v1",
        "state": {
            "appId": "fixture-app",
            "bridgeSessionId": "fixture-session",
            "currentPage": "page.login",
            "token": "raw-token-should-not-be-written",
        },
        "tree": {
            "page": "page.login",
            "elements": [
                {
                    "testId": "page.login",
                    "role": "page",
                    "page": "page.login",
                    "visible": True,
                    "enabled": True,
                    "bounds": {"x": 0, "y": 0, "width": 640, "height": 480},
                },
                {
                    "testId": "page.home",
                    "role": "page",
                    "page": "page.home",
                    "visible": True,
                    "enabled": True,
                    "value": "actual-raw-secret-token",
                    "bounds": {"x": 0, "y": 0, "width": 640, "height": 480},
                },
                {
                    "testId": "login.username",
                    "role": "input",
                    "page": "page.login",
                    "visible": True,
                    "enabled": True,
                    "bounds": {"x": 10, "y": 20, "width": 200, "height": 30},
                },
                {
                    "testId": "login.password",
                    "role": "password",
                    "page": "page.login",
                    "visible": True,
                    "enabled": True,
                    "sensitive": True,
                    "bounds": {"x": 10, "y": 50, "width": 200, "height": 30},
                },
                {
                    "testId": "profile.country",
                    "role": "combobox",
                    "page": "page.login",
                    "visible": True,
                    "enabled": True,
                    "bounds": {"x": 10, "y": 85, "width": 200, "height": 30},
                },
                {
                    "testId": "login.hidden",
                    "role": "input",
                    "page": "page.login",
                    "visible": False,
                    "enabled": True,
                    "bounds": {"x": 10, "y": 60, "width": 200, "height": 30},
                },
                {
                    "testId": "login.disabled",
                    "role": "input",
                    "page": "page.login",
                    "visible": True,
                    "enabled": False,
                    "bounds": {"x": 10, "y": 100, "width": 200, "height": 30},
                },
                {
                    "testId": "login.submit",
                    "role": "button",
                    "name": "Submit",
                    "page": "page.login",
                    "visible": True,
                    "enabled": True,
                    "bounds": {"x": 10, "y": 140, "width": 100, "height": 30},
                    "onClick": {"state": {"currentPage": "page.home"}},
                },
                {
                    "testId": "login.submit.secondary",
                    "role": "button",
                    "name": "Submit",
                    "page": "page.login",
                    "visible": True,
                    "enabled": True,
                    "bounds": {"x": 120, "y": 140, "width": 100, "height": 30},
                },
                {
                    "testId": "profile.save",
                    "role": "button",
                    "page": "page.profile",
                    "visible": True,
                    "enabled": True,
                    "bounds": {"x": 10, "y": 140, "width": 100, "height": 30},
                },
            ],
        },
    }


def locator_payload() -> dict[str, object]:
    return {
        "apiVersion": "runtime-validation-runner-v3/v1",
        "kind": "LocatorSet",
        "metadata": {"app": "fixture-app"},
        "locators": {
            "page.login": {"bridge": {"testId": "page.login", "page": "page.login"}},
            "page.home": {"bridge": {"testId": "page.home", "page": "page.home"}},
            "login.username": {"bridge": {"testId": "login.username", "page": "page.login"}},
            "login.password": {
                "bridge": {
                    "testId": "login.password",
                    "page": "page.login",
                    "role": "password",
                    "sensitive": True,
                }
            },
            "profile.country": {"bridge": {"testId": "profile.country", "page": "page.login"}},
            "login.hidden": {"bridge": {"testId": "login.hidden", "page": "page.login"}},
            "login.disabled": {"bridge": {"testId": "login.disabled", "page": "page.login"}},
            "login.submit": {"bridge": {"testId": "login.submit", "page": "page.login"}},
            "login.submit.by_name": {"bridge": {"role": "button", "name": "Submit", "page": "page.login"}},
            "profile.save": {"bridge": {"testId": "profile.save", "page": "page.profile"}},
        },
    }


def arrange_root(tmp_path: Path) -> tuple[Path, Path, Path, Path]:
    root = tmp_path / "automation"
    fixture = write_json(root / "fixtures" / "bridge-tree-login.json", fixture_payload())
    locators = write_yaml(root / "locators" / "controls.yaml", locator_payload())
    write_yaml(root / "runtime.yaml", runtime_payload())
    output_dir = root / "build" / "rvr-v3"
    postcondition = write_json(
        root / "postcondition.json",
        {"target": "page.home", "property": "visible", "equals": True},
    )
    return root, fixture, locators, postcondition


def run_observe(root: Path, fixture: Path, output_dir: Path) -> int:
    return main(
        [
            "observe",
            "--automation-root",
            str(root),
            "--fixture",
            str(fixture.relative_to(root)),
            "--output-dir",
            str(output_dir.relative_to(root)),
        ]
    )


def run_act(
    root: Path,
    locators: Path,
    fixture: Path,
    output_dir: Path,
    *,
    target: str,
    action: str,
    postcondition: Path | None = None,
    value: str | None = None,
    secret_ref: str | None = None,
    runtime_config: Path | None = None,
    delta_x: int | float | None = None,
    delta_y: int | float | None = None,
) -> int:
    args = [
        "act",
        "--automation-root",
        str(root),
        "--locators",
        str(locators.relative_to(root)),
        "--target",
        target,
        "--action",
        action,
        "--fixture",
        str(fixture.relative_to(root)),
        "--output-dir",
        str(output_dir.relative_to(root)),
    ]
    if postcondition is not None:
        args.extend(["--postcondition", str(postcondition.relative_to(root))])
    if value is not None:
        args.extend(["--value", value])
    if secret_ref is not None:
        args.extend(["--secret-ref", secret_ref])
    if runtime_config is not None:
        args.extend(["--runtime-config", str(runtime_config.relative_to(root))])
    if delta_x is not None:
        args.extend(["--delta-x", str(delta_x)])
    if delta_y is not None:
        args.extend(["--delta-y", str(delta_y)])
    return main(args)


def latest_run(output_dir: Path) -> Path:
    runs = sorted(path for path in output_dir.iterdir() if path.is_dir())
    assert runs
    return runs[-1]


def test_observe_and_act_help_text_no_longer_says_reserved() -> None:
    help_text = build_parser().format_help()

    assert "observe is reserved for a later implementation task" not in help_text
    assert "act is reserved for a later implementation task" not in help_text


def test_observe_rejects_irrelevant_command_options(tmp_path: Path) -> None:
    root, fixture, _locators, _postcondition = arrange_root(tmp_path)

    with pytest.raises(SystemExit) as exc_info:
        main(
            [
                "observe",
                "--automation-root",
                str(root),
                "--fixture",
                str(fixture.relative_to(root)),
                "--output-dir",
                "build/rvr-v3",
                "--scenario",
                "scenario.yaml",
            ]
        )

    assert exc_info.value.code == 2


def test_act_rejects_irrelevant_command_options(tmp_path: Path) -> None:
    root, fixture, locators, postcondition = arrange_root(tmp_path)

    assert main(
        [
            "act",
            "--automation-root",
            str(root),
            "--locators",
            str(locators.relative_to(root)),
            "--target",
            "login.submit",
            "--action",
            "click",
            "--postcondition",
            str(postcondition.relative_to(root)),
            "--fixture",
            str(fixture.relative_to(root)),
            "--output-dir",
            "build/rvr-v3",
            "--runtime-config",
            "runtime.yaml",
        ]
    ) == 2


def test_observe_writes_sanitized_state(tmp_path: Path) -> None:
    root, fixture, _locators, _postcondition = arrange_root(tmp_path)
    output_dir = root / "build" / "rvr-v3"

    assert run_observe(root, fixture, output_dir) == 0

    run_dir = latest_run(output_dir)
    state = read_json(run_dir / "sanitized" / "state.json")
    tree = read_json(run_dir / "sanitized" / "tree.json")
    summary = read_json(run_dir / "summary.json")
    assert state == {
        "appId": "[REDACTED_SECRET]",
        "bridgeSessionId": "[REDACTED_SECRET]",
        "currentPage": "page.login",
        "token": "[REDACTED_SECRET]",
    }
    assert tree["elements"]
    assert summary["status"] == "passed"
    assert summary["sanitizedArtifacts"] == ["sanitized/state.json", "sanitized/tree.json"]


def test_observe_redacts_common_secret_key_variants(tmp_path: Path) -> None:
    root, fixture, _locators, _postcondition = arrange_root(tmp_path)
    payload = fixture_payload()
    payload["state"] = {
        **payload["state"],  # type: ignore[operator]
        "accessToken": "raw-access-token",
        "refreshToken": "raw-refresh-token",
        "clientSecret": "raw-client-secret",
        "apiKey": "raw-api-key",
        "Password": "raw-password",
        "pin": "123456",
        "nested": {"session_token": "raw-nested-token", "safe": "kept"},
    }
    write_json(fixture, payload)

    assert run_observe(root, fixture, root / "build" / "rvr-v3") == 0

    serialized = (latest_run(root / "build" / "rvr-v3") / "sanitized" / "state.json").read_text(
        encoding="utf-8"
    )
    for raw_secret in (
        "raw-access-token",
        "raw-refresh-token",
        "raw-client-secret",
        "raw-api-key",
        "raw-password",
        "123456",
        "raw-nested-token",
    ):
        assert raw_secret not in serialized
    assert '"safe": "[REDACTED_SECRET]"' in serialized


def test_observe_rejects_duplicate_fixture_json_keys(tmp_path: Path) -> None:
    root, fixture, _locators, _postcondition = arrange_root(tmp_path)
    write_text(
        fixture,
        '{"apiVersion":"runtime-validation-runner-v3/v1","state":{},"state":{"token":"raw-token"}}',
    )

    assert run_observe(root, fixture, root / "build" / "rvr-v3") == 1


def test_act_resolves_logical_target_through_locator_yaml(tmp_path: Path) -> None:
    root, fixture, locators, _postcondition = arrange_root(tmp_path)
    output_dir = root / "build" / "rvr-v3"
    login_postcondition = write_json(
        root / "postcondition-login.json",
        {"target": "page.login", "property": "visible", "equals": True},
    )

    assert run_act(
        root,
        locators,
        fixture,
        output_dir,
        target="login.username",
        action="focus",
        postcondition=login_postcondition,
    ) == 0

    trace = read_json(latest_run(output_dir) / "trace.json")
    assert trace["status"] == "passed"
    assert trace["entries"][0] == {"action": "focus", "target": "login.username"}


def test_act_rejects_invisible_target(tmp_path: Path) -> None:
    root, fixture, locators, postcondition = arrange_root(tmp_path)

    assert (
        run_act(
            root,
            locators,
            fixture,
            root / "build" / "rvr-v3",
            target="login.hidden",
            action="focus",
            postcondition=postcondition,
        )
        == 1
    )


def test_act_rejects_disabled_target(tmp_path: Path) -> None:
    root, fixture, locators, postcondition = arrange_root(tmp_path)

    assert (
        run_act(
            root,
            locators,
            fixture,
            root / "build" / "rvr-v3",
            target="login.disabled",
            action="focus",
            postcondition=postcondition,
        )
        == 1
    )


def test_act_rejects_ambiguous_target(tmp_path: Path) -> None:
    root, fixture, locators, postcondition = arrange_root(tmp_path)

    assert (
        run_act(
            root,
            locators,
            fixture,
            root / "build" / "rvr-v3",
            target="login.submit.by_name",
            action="click",
            postcondition=postcondition,
        )
        == 1
    )


def test_act_rejects_wrong_page(tmp_path: Path) -> None:
    root, fixture, locators, postcondition = arrange_root(tmp_path)

    assert (
        run_act(
            root,
            locators,
            fixture,
            root / "build" / "rvr-v3",
            target="profile.save",
            action="click",
            postcondition=postcondition,
        )
        == 1
    )


def test_act_rejects_disallowed_action_for_role(tmp_path: Path) -> None:
    root, fixture, locators, postcondition = arrange_root(tmp_path)

    assert (
        run_act(
            root,
            locators,
            fixture,
            root / "build" / "rvr-v3",
            target="login.submit",
            action="toggle",
            postcondition=postcondition,
        )
        == 1
    )


@pytest.mark.parametrize("action", ("type", "select"))
def test_act_rejects_value_actions_before_dispatch(tmp_path: Path, action: str) -> None:
    root, fixture, locators, postcondition = arrange_root(tmp_path)
    output_dir = root / "build" / "rvr-v3"

    assert (
        run_act(
            root,
            locators,
            fixture,
            output_dir,
            target="login.username",
            action=action,
            postcondition=postcondition,
        )
        == 2
    )
    assert not output_dir.exists()


def test_act_types_plain_value_through_fixture_and_trace(tmp_path: Path) -> None:
    root, fixture, locators, _postcondition = arrange_root(tmp_path)
    output_dir = root / "build" / "rvr-v3"
    typed_postcondition = write_json(
        root / "postcondition-typed.json",
        {"target": "login.username", "property": "value", "equals": "alice"},
    )

    assert (
        run_act(
            root,
            locators,
            fixture,
            output_dir,
            target="login.username",
            action="type",
            value="alice",
            postcondition=typed_postcondition,
        )
        == 0
    )

    trace = read_json(latest_run(output_dir) / "trace.json")
    assert trace["entries"] == [
        {"action": "type", "secret": False, "target": "login.username", "value": "[REDACTED_SECRET]"},
        {
            "action": "wait",
            "condition": {
                "target": {"testId": "login.username", "page": "page.login"},
                "property": "value",
                "equals": "alice",
            },
        },
    ]


def test_act_types_secret_ref_without_leaking_value(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root, fixture, locators, _postcondition = arrange_root(tmp_path)
    output_dir = root / "build" / "rvr-v3"
    runtime_config = root / "runtime.yaml"
    monkeypatch.setenv("RVR_TEST_LOGIN_PASSWORD", "raw-password-value")
    secret_postcondition = write_json(
        root / "postcondition-secret.json",
        {"target": "page.login", "property": "visible", "equals": True},
    )

    assert (
        run_act(
            root,
            locators,
            fixture,
            output_dir,
            target="login.password",
            action="type",
            secret_ref="LOGIN_PASSWORD",
            runtime_config=runtime_config,
            postcondition=secret_postcondition,
        )
        == 0
    )

    trace_text = (latest_run(output_dir) / "trace.json").read_text(encoding="utf-8")
    assert "raw-password-value" not in trace_text
    assert "LOGIN_PASSWORD" in trace_text
    trace = json.loads(trace_text)
    assert trace["entries"][0] == {
        "action": "type",
        "secret": True,
        "secretRef": "LOGIN_PASSWORD",
        "target": "login.password",
        "value": "[REDACTED_SECRET]",
    }


def test_act_selects_value_through_fixture(tmp_path: Path) -> None:
    root, fixture, locators, _postcondition = arrange_root(tmp_path)
    output_dir = root / "build" / "rvr-v3"
    selected_postcondition = write_json(
        root / "postcondition-selected.json",
        {"target": "profile.country", "property": "value", "equals": "CN"},
    )

    assert (
        run_act(
            root,
            locators,
            fixture,
            output_dir,
            target="profile.country",
            action="select",
            value="CN",
            postcondition=selected_postcondition,
        )
        == 0
    )

    trace = read_json(latest_run(output_dir) / "trace.json")
    assert trace["entries"][0] == {
        "action": "select",
        "target": "profile.country",
        "value": "[REDACTED_SECRET]",
    }


def test_act_rejects_value_and_secret_ref_together(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root, fixture, locators, postcondition = arrange_root(tmp_path)
    monkeypatch.setenv("RVR_TEST_LOGIN_PASSWORD", "raw-password-value")

    assert (
        run_act(
            root,
            locators,
            fixture,
            root / "build" / "rvr-v3",
            target="login.password",
            action="type",
            value="raw-value",
            secret_ref="LOGIN_PASSWORD",
            runtime_config=root / "runtime.yaml",
            postcondition=postcondition,
        )
        == 2
    )


def test_act_rejects_secret_ref_without_runtime_config(tmp_path: Path) -> None:
    root, fixture, locators, postcondition = arrange_root(tmp_path)

    assert (
        run_act(
            root,
            locators,
            fixture,
            root / "build" / "rvr-v3",
            target="login.password",
            action="type",
            secret_ref="LOGIN_PASSWORD",
            postcondition=postcondition,
        )
        == 2
    )


@pytest.mark.parametrize(
    ("value", "secret_ref"),
    (("unexpected", None), (None, "LOGIN_PASSWORD")),
)
def test_act_rejects_value_inputs_for_click(
    tmp_path: Path,
    value: str | None,
    secret_ref: str | None,
) -> None:
    root, fixture, locators, postcondition = arrange_root(tmp_path)

    assert (
        run_act(
            root,
            locators,
            fixture,
            root / "build" / "rvr-v3",
            target="login.submit",
            action="click",
            value=value,
            secret_ref=secret_ref,
            postcondition=postcondition,
        )
        == 2
    )


def test_act_requires_postcondition_for_mutating_action(tmp_path: Path) -> None:
    root, fixture, locators, _postcondition = arrange_root(tmp_path)

    assert (
        run_act(
            root,
            locators,
            fixture,
            root / "build" / "rvr-v3",
            target="login.submit",
            action="click",
        )
        == 2
    )


def test_act_rejects_scenario_only_ensure_before_dispatch(tmp_path: Path) -> None:
    root, fixture, locators, postcondition = arrange_root(tmp_path)
    output_dir = root / "build" / "rvr-v3"

    assert (
        run_act(
            root,
            locators,
            fixture,
            output_dir,
            target="login.submit",
            action="ensure",
            postcondition=postcondition,
        )
        == 2
    )
    assert not output_dir.exists()


def test_act_rejects_zero_delta_drag_before_dispatch(tmp_path: Path) -> None:
    root, fixture, locators, postcondition = arrange_root(tmp_path)
    output_dir = root / "build" / "rvr-v3"

    assert (
        run_act(
            root,
            locators,
            fixture,
            output_dir,
            target="login.submit",
            action="drag",
            postcondition=postcondition,
            delta_x=0,
            delta_y=0,
        )
        == 2
    )
    assert not output_dir.exists()


@pytest.mark.parametrize(
    ("delta_x", "delta_y", "field"),
    (
        (True, 1, "deltaX"),
        (1, float("nan"), "deltaY"),
        (float("inf"), 1, "deltaX"),
        (1, float("-inf"), "deltaY"),
    ),
)
def test_direct_act_rejects_non_finite_or_boolean_drag_delta(
    tmp_path: Path,
    delta_x: object,
    delta_y: object,
    field: str,
) -> None:
    root, fixture, locators, postcondition = arrange_root(tmp_path)
    output_dir = root / "build" / "rvr-v3"

    with pytest.raises(RunnerError, match=f"Action drag {field} must be a finite number"):
        act(
            automation_root=root,
            locators=locators.relative_to(root),
            target="login.submit",
            action="drag",
            fixture=fixture.relative_to(root),
            output_dir=output_dir.relative_to(root),
            postcondition=postcondition.relative_to(root),
            delta_x=delta_x,
            delta_y=delta_y,
        )

    assert not output_dir.exists()


def test_act_fails_when_postcondition_fails(tmp_path: Path) -> None:
    root, fixture, locators, _postcondition = arrange_root(tmp_path)
    failing_postcondition = write_json(
        root / "postcondition.json",
        {"target": "page.home", "property": "visible", "equals": False},
    )

    assert (
        run_act(
            root,
            locators,
            fixture,
            root / "build" / "rvr-v3",
            target="login.submit",
            action="click",
            postcondition=failing_postcondition,
        )
        == 1
    )


def test_act_json_error_redacts_failed_postcondition_data(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    root, fixture, locators, _postcondition = arrange_root(tmp_path)
    failing_postcondition = write_json(
        root / "postcondition.json",
        {
            "target": "page.home",
            "property": "value",
            "equals": "expected-client-secret",
        },
    )

    status = main(
        [
            "act",
            "--automation-root",
            str(root),
            "--locators",
            str(locators.relative_to(root)),
            "--target",
            "login.submit",
            "--action",
            "click",
            "--postcondition",
            str(failing_postcondition.relative_to(root)),
            "--fixture",
            str(fixture.relative_to(root)),
            "--output-dir",
            "build/rvr-v3",
            "--json",
        ]
    )

    output = capsys.readouterr().out
    assert status == 1
    assert "actual-raw-secret-token" not in output
    assert "expected-client-secret" not in output
    payload = json.loads(output)
    assert payload["data"]["actual"] == "[REDACTED_SECRET]"
    assert payload["data"]["expected"] == "[REDACTED_SECRET]"


def test_act_rejects_duplicate_postcondition_json_keys(tmp_path: Path) -> None:
    root, fixture, locators, postcondition = arrange_root(tmp_path)
    write_text(
        postcondition,
        '{"target":"page.home","property":"visible","equals":true,"equals":false}',
    )

    assert (
        run_act(
            root,
            locators,
            fixture,
            root / "build" / "rvr-v3",
            target="login.submit",
            action="click",
            postcondition=postcondition,
        )
        == 1
    )


def test_act_writes_passed_trace_when_postcondition_passes(tmp_path: Path) -> None:
    root, fixture, locators, postcondition = arrange_root(tmp_path)
    output_dir = root / "build" / "rvr-v3"

    assert (
        run_act(
            root,
            locators,
            fixture,
            output_dir,
            target="login.submit",
            action="click",
            postcondition=postcondition,
        )
        == 0
    )

    run_dir = latest_run(output_dir)
    trace = read_json(run_dir / "trace.json")
    summary = read_json(run_dir / "summary.json")
    assert trace["status"] == "passed"
    assert trace["entries"] == [
        {"action": "click", "target": "login.submit"},
        {
            "action": "wait",
            "condition": {
                "target": {"testId": "page.home", "page": "page.home"},
                "property": "visible",
                "equals": True,
            },
        },
    ]
    assert summary["status"] == "passed"
    assert summary["sanitizedArtifacts"] == ["sanitized/state.json"]


def test_act_waits_for_postcondition_without_pre_finding_action_target(tmp_path: Path) -> None:
    root, fixture, locators, _postcondition = arrange_root(tmp_path)
    output_dir = root / "build" / "rvr-v3"
    wait_condition = write_json(
        root / "wait-condition.json",
        {"target": "login.username", "property": "visible", "equals": True},
    )

    assert (
        run_act(
            root,
            locators,
            fixture,
            output_dir,
            target="login.submit",
            action="wait",
            postcondition=wait_condition,
        )
        == 0
    )

    trace = read_json(latest_run(output_dir) / "trace.json")
    assert trace["entries"] == [
        {
            "action": "wait",
            "condition": {
                "target": {"testId": "login.username", "page": "page.login"},
                "property": "visible",
                "equals": True,
            },
        }
    ]
