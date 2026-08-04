from __future__ import annotations

import json
from collections.abc import Callable
from copy import deepcopy
from pathlib import Path
from typing import Any

import pytest
import yaml

from rvr_v3.cli import main
from rvr_v3.jsonrpc import ERROR_SECURITY_DENIED, ERROR_TARGET_NOT_FOUND, make_error, make_success
from rvr_v3.runner import (
    RunnerError,
    _LIVE_PROPERTY_WAIT_INTERVAL_SECONDS,
    _live_condition_timeout_seconds,
    _read_redacted_tail_lines,
    _redact_inline_secrets,
    _resolve_log_glob,
)
from rvr_v3.validation import _canonical_digest, _scenario_hash_payload


_TEST_MAX_LOG_TAIL_BYTES = 1024 * 1024
_TEST_MAX_LOG_SOURCE_FILES = 100


class FakeTransport:
    def __init__(self, response_for_request: Callable[[dict[str, Any]], dict[str, Any]]) -> None:
        self._response_for_request = response_for_request
        self.sent: list[dict[str, Any]] = []
        self.closed = False

    async def send(self, message: str) -> None:
        self.sent.append(json.loads(message))

    async def recv(self) -> str:
        assert self.sent
        return json.dumps(self._response_for_request(self.sent[-1]))

    async def close(self) -> None:
        self.closed = True


class FakeBridgeServer:
    def __init__(
        self,
        *,
        bridge_session_id: str = "session-live",
        window_binding: str = "window-live",
        response_session_id: str | None = None,
        response_window_binding: str | None = None,
    ) -> None:
        self.bridge_session_id = bridge_session_id
        self.window_binding = window_binding
        self.response_session_id = response_session_id or bridge_session_id
        self.response_window_binding = response_window_binding or window_binding
        self.requests: list[dict[str, Any]] = []
        self.transports: list[FakeTransport] = []
        self.current_page = "page.login"
        self.defer_click_page_transition = False
        self.pending_home_transition = False
        self.focused = False
        self.dragged = False
        self.right_clicked = False
        self.double_clicked = False
        self.last_key_chord: tuple[str, list[str]] | None = None
        self.typed_value: str | None = None
        self.selected_value: str | None = None
        self.fail_property_after_wait = False
        self.home_property_reads = 0
        self.home_transition_after_property_reads: int | None = None
        self.bridge_logs = [
            {"level": "info", "message": "login view ready"},
            {"level": "warning", "message": "token=raw-bridge-token"},
        ]

    async def transport_factory(self, _url: str, _headers: dict[str, str]) -> FakeTransport:
        transport = FakeTransport(self.response_for_request)
        self.transports.append(transport)
        return transport

    def response_for_request(self, request: dict[str, Any]) -> dict[str, Any]:
        self.requests.append(deepcopy(request))
        method = str(request["method"])
        params = request.get("params")
        assert isinstance(params, dict)
        if params.get("bridgeSessionId") != self.bridge_session_id:
            return make_error(
                request["id"],
                ERROR_SECURITY_DENIED,
                "wrong bridge session",
                self._binding_payload(),
            )
        if params.get("windowBinding") != self.window_binding:
            return make_error(
                request["id"],
                ERROR_SECURITY_DENIED,
                "wrong window binding",
                self._binding_payload(),
            )

        if method == "rvr.state":
            result = self._state()
        elif method == "rvr.tree":
            result = self._tree()
        elif method == "rvr.logs":
            result = self._logs(params)
        elif method == "rvr.find":
            result = self._find(params["locator"])
        elif method == "rvr.focus":
            self.focused = True
            result = self._state()
        elif method == "rvr.click":
            if self.defer_click_page_transition:
                self.pending_home_transition = True
            else:
                self.current_page = "page.home"
            result = self._state()
        elif method == "rvr.drag":
            self.dragged = True
            result = self._state()
        elif method == "rvr.type":
            self.typed_value = str(params["value"])
            result = self._state()
        elif method == "rvr.select":
            self.selected_value = str(params["value"])
            result = self._state()
        elif method == "rvr.rightClick":
            self.right_clicked = True
            result = self._state()
        elif method == "rvr.doubleClick":
            self.double_clicked = True
            result = self._state()
        elif method == "rvr.keyChord":
            self.last_key_chord = (str(params["key"]), list(params["modifiers"]))
            result = {
                **self._state(),
                "dispatchMode": "qt-bound-window-key-event",
            }
        elif method == "rvr.property":
            if (
                self.fail_property_after_wait
                and params["locator"].get("testId") == "page.home"
                and self.home_property_reads > 0
            ):
                return make_error(request["id"], ERROR_TARGET_NOT_FOUND, "target not found")
            result = self._property(params["locator"], str(params["name"]))
        elif method == "rvr.wait":
            result = self._wait(params["condition"])
        else:
            raise AssertionError(f"unexpected bridge method: {method}")
        return make_success(request["id"], result)

    def _binding_payload(self) -> dict[str, Any]:
        return {
            "bridgeSessionId": self.response_session_id,
            "windowBinding": self.response_window_binding,
        }

    def _state(self) -> dict[str, Any]:
        return {
            **self._binding_payload(),
            "appId": "live-app",
            "currentPage": self.current_page,
            "accessToken": "raw-live-token",
        }

    def _tree(self) -> dict[str, Any]:
        return {
            **self._binding_payload(),
            "page": self.current_page,
            "elements": [
                {
                    "testId": "login.submit",
                    "role": "button",
                    "page": "page.login",
                    "visible": self.current_page == "page.login",
                    "enabled": True,
                },
                {
                    "testId": "page.home",
                    "role": "page",
                    "page": "page.home",
                    "visible": self.current_page == "page.home",
                    "enabled": True,
                },
            ],
        }

    def _logs(self, params: dict[str, Any]) -> dict[str, Any]:
        tail_lines = int(params.get("tailLines", 200))
        return {
            **self._binding_payload(),
            "entries": self.bridge_logs[-tail_lines:],
        }

    def _find(self, locator: dict[str, Any]) -> dict[str, Any]:
        test_id = locator.get("testId")
        return {
            **self._binding_payload(),
            "testId": test_id,
            "role": "input" if test_id == "login.username" else "button",
            "page": locator.get("page"),
            "visible": True,
            "enabled": True,
        }

    def _property(self, locator: dict[str, Any], name: str) -> Any:
        test_id = locator.get("testId")
        if name == "focused" and test_id == "login.username":
            return self.focused
        if name == "value" and test_id == "login.username":
            return "dragged" if self.dragged else "idle"
        if name == "text" and test_id == "login.username":
            if self.last_key_chord is not None:
                key, modifiers = self.last_key_chord
                return "+".join([*modifiers, key])
            if self.double_clicked:
                return "double-clicked"
            if self.right_clicked:
                return "right-clicked"
            return "idle"
        if name == "value" and test_id == "profile.country":
            return self.selected_value
        if name == "visible" and test_id == "page.home":
            self.home_property_reads += 1
            if (
                self.pending_home_transition
                and self.home_transition_after_property_reads is not None
                and self.home_property_reads >= self.home_transition_after_property_reads
            ):
                self.current_page = "page.home"
                self.pending_home_transition = False
            return self.current_page == "page.home"
        return None

    def _wait(self, condition: dict[str, Any]) -> dict[str, Any]:
        if (
            self.pending_home_transition
            and condition["target"].get("testId") == "page.home"
            and condition["property"] == "visible"
        ):
            self.current_page = "page.home"
            self.pending_home_transition = False
        assert self._property(condition["target"], str(condition["property"])) == condition["equals"]
        return self._state()


@pytest.fixture(autouse=True)
def restore_bridge_transport(monkeypatch: pytest.MonkeyPatch) -> None:
    import rvr_v3.bridge_client as bridge_client

    monkeypatch.setattr(bridge_client, "_TEST_TRANSPORT_FACTORY", None, raising=False)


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


def locator_payload() -> dict[str, object]:
    review = {
        "state": "reviewed",
        "reviewer": "live-test",
        "reviewStamp": {"reviewedAt": "2026-07-08T00:00:00Z", "traceHash": "sha256:trace"},
    }
    return {
        "apiVersion": "runtime-validation-runner-v3/v1",
        "kind": "LocatorSet",
        "metadata": {"app": "live-app"},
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


def reviewed_scenario(locators: dict[str, object]) -> dict[str, object]:
    scenario: dict[str, object] = {
        "apiVersion": "runtime-validation-runner-v3/v1",
        "kind": "Scenario",
        "metadata": {
            "id": "scenario.live-login",
            "proofMode": "fixture",
            "review": {
                "state": "reviewed",
                "reviewer": "live-test",
                "reviewStamp": {
                    "reviewedAt": "2026-07-08T00:00:00Z",
                    "scenarioHash": "",
                    "locatorHash": _canonical_digest(locators),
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
    stamp["scenarioHash"] = _canonical_digest(_scenario_hash_payload(scenario))  # type: ignore[index]
    return scenario


def reviewed_scenario_with_cleanup(locators: dict[str, object]) -> dict[str, object]:
    scenario = reviewed_scenario(locators)
    scenario["testData"] = {"ownership": {"prefix": "e2e-owned-"}}
    scenario["cleanup"] = [
        {
            "action": "delete_if_exists",
            "target": "login.username",
            "match": {"objectName": "e2e-owned-username"},
            "notFoundOk": True,
        }
    ]
    scenario["finalStateAssertions"] = [
        {"target": "page.home", "property": "visible", "equals": True}
    ]
    stamp = scenario["metadata"]["review"]["reviewStamp"]  # type: ignore[index]
    stamp["scenarioHash"] = _canonical_digest(_scenario_hash_payload(scenario))  # type: ignore[index]
    return scenario


def runtime_payload() -> dict[str, object]:
    return {
        "apiVersion": "runtime-validation-runner-v3/v1",
        "kind": "RuntimeConfig",
        "metadata": {"env": "live-test"},
        "secrets": {"LOGIN_PASSWORD": {"env": "RVR_TEST_LOGIN_PASSWORD"}},
        "evidence": {"mode": "redacted-summary"},
    }


def arrange_root(tmp_path: Path) -> tuple[Path, Path, Path, Path, Path]:
    root = tmp_path / "automation"
    locators_doc = locator_payload()
    scenario_doc = reviewed_scenario(locators_doc)
    scenario = write_yaml(root / "scenario.yaml", scenario_doc)
    locators = write_yaml(root / "locators.yaml", locators_doc)
    runtime = write_yaml(root / "runtime.yaml", runtime_payload())
    output_dir = root / "build" / "rvr-v3"
    return root, scenario, locators, runtime, output_dir


def latest_run(output_dir: Path) -> Path:
    runs = sorted(path for path in output_dir.iterdir() if path.is_dir())
    assert runs
    return runs[-1]


def install_fake_bridge(monkeypatch: pytest.MonkeyPatch, server: FakeBridgeServer) -> None:
    import rvr_v3.bridge_client as bridge_client

    monkeypatch.setattr(bridge_client, "_TEST_TRANSPORT_FACTORY", server.transport_factory, raising=False)


def live_options(root: Path, output_dir: Path) -> list[str]:
    return [
        "--automation-root",
        str(root),
        "--bridge-url",
        "ws://127.0.0.1:8765",
        "--token-env",
        "RVR_LIVE_TOKEN",
        "--bridge-session-id",
        "session-live",
        "--window-binding",
        "window-live",
        "--output-dir",
        str(output_dir.relative_to(root)),
    ]


def command_args_without_backend(
    command: str,
    root: Path,
    scenario: Path,
    locators: Path,
    runtime: Path,
    output_dir: Path,
) -> list[str]:
    args = [
        command,
        "--automation-root",
        str(root),
        "--output-dir",
        str(output_dir.relative_to(root)),
    ]
    if command == "act":
        args.extend(
            [
                "--locators",
                str(locators.relative_to(root)),
                "--target",
                "login.username",
                "--action",
                "focus",
            ]
        )
    if command == "run":
        args.extend(
            [
                "--scenario",
                str(scenario.relative_to(root)),
                "--locators",
                str(locators.relative_to(root)),
                "--runtime-config",
                str(runtime.relative_to(root)),
            ]
        )
    return args


@pytest.mark.parametrize("command", ("observe", "act", "run"))
def test_backend_selection_rejects_missing_backend_before_side_effects(
    tmp_path: Path,
    command: str,
) -> None:
    root, scenario, locators, runtime, output_dir = arrange_root(tmp_path)

    status = main(command_args_without_backend(command, root, scenario, locators, runtime, output_dir))

    assert status == 2
    assert not output_dir.exists()


@pytest.mark.parametrize("command", ("observe", "act", "run"))
def test_backend_selection_rejects_fixture_and_bridge_url_before_side_effects(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    command: str,
) -> None:
    root, scenario, locators, runtime, output_dir = arrange_root(tmp_path)
    fixture = write_json(root / "fixture.json", {"apiVersion": "runtime-validation-runner-v3/v1"})
    server = FakeBridgeServer()
    install_fake_bridge(monkeypatch, server)
    monkeypatch.setenv("RVR_LIVE_TOKEN", "secret-token")
    args = [
        *command_args_without_backend(command, root, scenario, locators, runtime, output_dir),
        "--fixture",
        str(fixture.relative_to(root)),
        "--bridge-url",
        "ws://127.0.0.1:8765",
        "--token-env",
        "RVR_LIVE_TOKEN",
        "--bridge-session-id",
        "session-live",
        "--window-binding",
        "window-live",
    ]

    status = main(args)

    assert status == 2
    assert server.requests == []
    assert not output_dir.exists()


def test_observe_can_use_live_bridge_url_and_token_env(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root, _scenario, _locators, _runtime, output_dir = arrange_root(tmp_path)
    server = FakeBridgeServer()
    install_fake_bridge(monkeypatch, server)
    monkeypatch.setenv("RVR_LIVE_TOKEN", "secret-token")

    assert main(["observe", *live_options(root, output_dir)]) == 0

    request = server.requests[0]
    assert request["method"] == "rvr.state"
    assert request["params"]["bridgeSessionId"] == "session-live"
    assert request["params"]["windowBinding"] == "window-live"
    state = read_json(latest_run(output_dir) / "sanitized" / "state.json")
    tree = read_json(latest_run(output_dir) / "sanitized" / "tree.json")
    assert state["accessToken"] == "[REDACTED_SECRET]"
    assert tree["bridgeSessionId"] == "[REDACTED_SECRET]"
    assert [request["method"] for request in server.requests] == ["rvr.state", "rvr.tree"]


def test_act_can_use_live_bridge_url_and_token_env(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root, _scenario, locators, _runtime, output_dir = arrange_root(tmp_path)
    server = FakeBridgeServer()
    install_fake_bridge(monkeypatch, server)
    monkeypatch.setenv("RVR_LIVE_TOKEN", "secret-token")

    assert main(
        [
            "act",
            *live_options(root, output_dir),
            "--locators",
            str(locators.relative_to(root)),
            "--target",
            "login.username",
            "--action",
            "focus",
            "--postcondition",
            str(write_json(
                root / "postcondition.json",
                {"target": "login.username", "property": "focused", "equals": True},
            ).relative_to(root)),
        ]
    ) == 0

    methods = [request["method"] for request in server.requests]
    assert methods == ["rvr.find", "rvr.focus", "rvr.property", "rvr.state"]
    assert all(request["params"]["bridgeSessionId"] == "session-live" for request in server.requests)
    assert all(request["params"]["windowBinding"] == "window-live" for request in server.requests)


def test_act_can_dispatch_live_drag_with_delta(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root, _scenario, locators, _runtime, output_dir = arrange_root(tmp_path)
    server = FakeBridgeServer()
    install_fake_bridge(monkeypatch, server)
    monkeypatch.setenv("RVR_LIVE_TOKEN", "secret-token")

    assert main(
        [
            "act",
            *live_options(root, output_dir),
            "--locators",
            str(locators.relative_to(root)),
            "--target",
            "login.username",
            "--action",
            "drag",
            "--delta-x",
            "120",
            "--postcondition",
            str(write_json(
                root / "postcondition.json",
                {"target": "login.username", "property": "value", "equals": "dragged"},
            ).relative_to(root)),
        ]
    ) == 0

    drag_request = next(request for request in server.requests if request["method"] == "rvr.drag")
    assert drag_request["params"]["locator"]["testId"] == "login.username"
    assert drag_request["params"]["deltaX"] == 120
    assert drag_request["params"]["deltaY"] == 0


@pytest.mark.parametrize(
    ("action", "method", "expected_text"),
    (
        ("rightClick", "rvr.rightClick", "right-clicked"),
        ("doubleClick", "rvr.doubleClick", "double-clicked"),
    ),
)
def test_act_can_dispatch_live_extended_pointer_action(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    action: str,
    method: str,
    expected_text: str,
) -> None:
    root, _scenario, locators, _runtime, output_dir = arrange_root(tmp_path)
    server = FakeBridgeServer()
    install_fake_bridge(monkeypatch, server)
    monkeypatch.setenv("RVR_LIVE_TOKEN", "secret-token")

    assert main(
        [
            "act",
            *live_options(root, output_dir),
            "--locators",
            str(locators.relative_to(root)),
            "--target",
            "login.username",
            "--action",
            action,
            "--postcondition",
            str(write_json(
                root / "postcondition.json",
                {"target": "login.username", "property": "text", "equals": expected_text},
            ).relative_to(root)),
        ]
    ) == 0

    action_request = next(request for request in server.requests if request["method"] == method)
    assert action_request["params"]["locator"]["testId"] == "login.username"


def test_act_can_dispatch_live_type_with_secret_ref(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root, _scenario, locators, runtime, output_dir = arrange_root(tmp_path)
    server = FakeBridgeServer()
    install_fake_bridge(monkeypatch, server)
    monkeypatch.setenv("RVR_LIVE_TOKEN", "secret-token")
    monkeypatch.setenv("RVR_TEST_LOGIN_PASSWORD", "raw-password-value")

    assert main(
        [
            "act",
            *live_options(root, output_dir),
            "--locators",
            str(locators.relative_to(root)),
            "--target",
            "login.username",
            "--action",
            "type",
            "--secret-ref",
            "LOGIN_PASSWORD",
            "--runtime-config",
            str(runtime.relative_to(root)),
            "--postcondition",
            str(write_json(
                root / "postcondition.json",
                {"target": "login.username", "property": "focused", "equals": False},
            ).relative_to(root)),
        ]
    ) == 0

    type_request = next(request for request in server.requests if request["method"] == "rvr.type")
    assert type_request["params"]["locator"]["testId"] == "login.username"
    assert type_request["params"]["value"] == "raw-password-value"
    assert type_request["params"]["secret"] is True
    trace_text = (latest_run(output_dir) / "trace.json").read_text(encoding="utf-8")
    assert "raw-password-value" not in trace_text
    assert "LOGIN_PASSWORD" in trace_text


def test_act_can_dispatch_live_select_with_value(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root, _scenario, locators, _runtime, output_dir = arrange_root(tmp_path)
    server = FakeBridgeServer()
    install_fake_bridge(monkeypatch, server)
    monkeypatch.setenv("RVR_LIVE_TOKEN", "secret-token")

    assert main(
        [
            "act",
            *live_options(root, output_dir),
            "--locators",
            str(locators.relative_to(root)),
            "--target",
            "profile.country",
            "--action",
            "select",
            "--value",
            "CN",
            "--postcondition",
            str(write_json(
                root / "postcondition.json",
                {"target": "profile.country", "property": "value", "equals": "CN"},
            ).relative_to(root)),
        ]
    ) == 0

    select_request = next(request for request in server.requests if request["method"] == "rvr.select")
    assert select_request["params"]["locator"]["testId"] == "profile.country"
    assert select_request["params"]["value"] == "CN"


def test_run_can_write_live_success_record(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root, scenario, locators, runtime, output_dir = arrange_root(tmp_path)
    server = FakeBridgeServer()
    install_fake_bridge(monkeypatch, server)
    monkeypatch.setenv("RVR_LIVE_TOKEN", "secret-token")

    assert main(
        [
            "run",
            *live_options(root, output_dir),
            "--scenario",
            str(scenario.relative_to(root)),
            "--locators",
            str(locators.relative_to(root)),
            "--runtime-config",
            str(runtime.relative_to(root)),
            "--proof-mode",
            "live",
        ]
    ) == 0

    result = read_json(latest_run(output_dir) / "result.json")
    scenario_doc = yaml.safe_load(scenario.read_text(encoding="utf-8"))
    locator_doc = yaml.safe_load(locators.read_text(encoding="utf-8"))
    assert result["apiVersion"] == "runtime-validation-runner-v3/v1"
    assert result["kind"] == "RunResult"
    assert result["executionStatus"] == "passed"
    assert result["proofMode"] == "live"
    assert result["releaseReady"] is True
    assert result["scenarioHash"] == _canonical_digest(_scenario_hash_payload(scenario_doc))
    assert result["locatorHash"] == _canonical_digest(locator_doc)


@pytest.mark.parametrize(
    ("action", "method", "property_name", "expected", "delta"),
    (
        ("rightClick", "rvr.rightClick", "text", "right-clicked", None),
        ("doubleClick", "rvr.doubleClick", "text", "double-clicked", None),
        ("drag", "rvr.drag", "value", "dragged", (120, -4.5)),
    ),
)
def test_reviewed_live_run_dispatches_extended_pointer_action_with_feedback_and_hashes(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    action: str,
    method: str,
    property_name: str,
    expected: str,
    delta: tuple[int | float, int | float] | None,
) -> None:
    root = tmp_path / "automation"
    locator_doc = locator_payload()
    scenario_doc = reviewed_scenario(locator_doc)
    step: dict[str, object] = {
        "action": action,
        "target": "login.username",
        "postcondition": {
            "target": "login.username",
            "property": property_name,
            "equals": expected,
        },
    }
    if delta is not None:
        step["deltaX"], step["deltaY"] = delta
    scenario_doc["steps"] = [step]
    stamp = scenario_doc["metadata"]["review"]["reviewStamp"]  # type: ignore[index]
    stamp["scenarioHash"] = _canonical_digest(_scenario_hash_payload(scenario_doc))  # type: ignore[index]
    scenario = write_yaml(root / "scenario.yaml", scenario_doc)
    locators = write_yaml(root / "locators.yaml", locator_doc)
    runtime = write_yaml(root / "runtime.yaml", runtime_payload())
    output_dir = root / "build" / "rvr-v3"
    server = FakeBridgeServer()
    install_fake_bridge(monkeypatch, server)
    monkeypatch.setenv("RVR_LIVE_TOKEN", "secret-token")

    assert main(
        [
            "run",
            *live_options(root, output_dir),
            "--scenario",
            str(scenario.relative_to(root)),
            "--locators",
            str(locators.relative_to(root)),
            "--runtime-config",
            str(runtime.relative_to(root)),
            "--proof-mode",
            "live",
        ]
    ) == 0

    action_request = next(request for request in server.requests if request["method"] == method)
    assert action_request["params"]["locator"]["testId"] == "login.username"
    if delta is not None:
        assert action_request["params"]["deltaX"] == delta[0]
        assert action_request["params"]["deltaY"] == delta[1]
    run_dir = latest_run(output_dir)
    trace = read_json(run_dir / "trace.json")
    feedback_path = f"sanitized/live-feedback/step-000-{action}.json"
    assert trace["entries"][0]["evidencePaths"] == [feedback_path]  # type: ignore[index]
    feedback = read_json(run_dir / feedback_path)
    assert feedback["action"]["action"] == action  # type: ignore[index]
    assert feedback["actionResult"]["currentPage"] == "page.login"  # type: ignore[index]
    result = read_json(run_dir / "result.json")
    assert result["executionStatus"] == "passed"
    assert result["proofMode"] == "live"
    assert result["releaseReady"] is True
    assert result["scenarioHash"] == _canonical_digest(_scenario_hash_payload(scenario_doc))
    assert result["locatorHash"] == _canonical_digest(locator_doc)


def test_live_act_click_with_runtime_config_writes_feedback(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root, _scenario, locators, runtime, output_dir = arrange_root(tmp_path)
    postcondition = write_json(
        root / "postcondition.json",
        {"target": "page.home", "property": "visible", "equals": True},
    )
    server = FakeBridgeServer()
    install_fake_bridge(monkeypatch, server)
    monkeypatch.setenv("RVR_LIVE_TOKEN", "secret-token")

    assert main(
        [
            "act",
            *live_options(root, output_dir),
            "--locators",
            str(locators.relative_to(root)),
            "--target",
            "login.submit",
            "--action",
            "click",
            "--postcondition",
            str(postcondition.relative_to(root)),
            "--runtime-config",
            str(runtime.relative_to(root)),
        ]
    ) == 0

    run_dir = latest_run(output_dir)
    trace = read_json(run_dir / "trace.json")
    feedback_path = "sanitized/live-feedback/step-000-click.json"
    assert trace["entries"][0]["evidencePaths"] == [feedback_path]  # type: ignore[index]
    feedback = read_json(run_dir / feedback_path)
    assert feedback["action"]["action"] == "click"  # type: ignore[index]
    assert feedback["actionResult"]["currentPage"] == "page.home"  # type: ignore[index]
    assert feedback["postActionState"]["currentPage"] == "page.home"  # type: ignore[index]


def test_run_can_use_runtime_configured_live_bridge_and_env_file(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root, scenario, locators, runtime, output_dir = arrange_root(tmp_path)
    runtime.write_text(
        """
apiVersion: runtime-validation-runner-v3/v1
kind: RuntimeConfig
metadata:
  env: live-test
envFile: .env
bridge:
  url: ws://127.0.0.1:8765
  tokenEnv: RVR_LIVE_TOKEN
  bridgeSessionId: session-live
  windowBinding: window-live
secrets:
  LOGIN_PASSWORD:
    env: RVR_TEST_LOGIN_PASSWORD
evidence:
  mode: redacted-summary
""",
        encoding="utf-8",
    )
    (root / ".env").write_text(
        "\n".join(
            [
                "RVR_LIVE_TOKEN=secret-token",
                "RVR_TEST_LOGIN_PASSWORD=raw-password-value",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    monkeypatch.delenv("RVR_LIVE_TOKEN", raising=False)
    server = FakeBridgeServer()
    install_fake_bridge(monkeypatch, server)

    assert main(
        [
            "run",
            "--automation-root",
            str(root),
            "--scenario",
            str(scenario.relative_to(root)),
            "--locators",
            str(locators.relative_to(root)),
            "--runtime-config",
            str(runtime.relative_to(root)),
            "--output-dir",
            str(output_dir.relative_to(root)),
            "--proof-mode",
            "live",
        ]
    ) == 0

    assert server.requests
    assert all(request["params"]["bridgeSessionId"] == "session-live" for request in server.requests)
    assert all(request["params"]["windowBinding"] == "window-live" for request in server.requests)


def test_act_can_dispatch_live_key_chord_without_action_target(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root, _scenario, locators, _runtime, output_dir = arrange_root(tmp_path)
    server = FakeBridgeServer()
    install_fake_bridge(monkeypatch, server)
    monkeypatch.setenv("RVR_LIVE_TOKEN", "secret-token")

    assert main(
        [
            "act",
            *live_options(root, output_dir),
            "--locators",
            str(locators.relative_to(root)),
            "--action",
            "keyChord",
            "--key",
            "B",
            "--modifier",
            "Ctrl",
            "--modifier",
            "Shift",
            "--postcondition",
            str(
                write_json(
                    root / "postcondition.json",
                    {
                        "target": "login.username",
                        "property": "text",
                        "equals": "Ctrl+Shift+B",
                    },
                ).relative_to(root)
            ),
        ]
    ) == 0

    key_request = next(request for request in server.requests if request["method"] == "rvr.keyChord")
    assert key_request["params"]["key"] == "B"
    assert key_request["params"]["modifiers"] == ["Ctrl", "Shift"]
    assert key_request["params"]["bridgeSessionId"] == "session-live"
    assert key_request["params"]["windowBinding"] == "window-live"
    assert all(request["method"] != "rvr.find" for request in server.requests)

    run_dir = latest_run(output_dir)
    trace = read_json(run_dir / "trace.json")
    assert trace["entries"][0]["action"] == "keyChord"  # type: ignore[index]
    feedback = read_json(run_dir / "sanitized" / "live-feedback" / "step-000-keyChord.json")
    assert feedback["actionResult"]["dispatchMode"] == "qt-bound-window-key-event"  # type: ignore[index]


@pytest.mark.parametrize(
    ("extra_options", "expected_error"),
    (
        ([], "requires a non-empty canonical --key"),
        (["--key", "B", "--modifier", "Control"], "unsupported modifier: Control"),
        (
            ["--key", "B", "--modifier", "Ctrl", "--modifier", "Ctrl"],
            "modifiers must be unique",
        ),
    ),
)
def test_live_key_chord_rejects_invalid_input_before_bridge_dispatch(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    extra_options: list[str],
    expected_error: str,
) -> None:
    root, _scenario, locators, _runtime, output_dir = arrange_root(tmp_path)
    server = FakeBridgeServer()
    install_fake_bridge(monkeypatch, server)
    monkeypatch.setenv("RVR_LIVE_TOKEN", "secret-token")

    status = main(
        [
            "act",
            *live_options(root, output_dir),
            "--locators",
            str(locators.relative_to(root)),
            "--action",
            "keyChord",
            "--postcondition",
            str(
                write_json(
                    root / "postcondition.json",
                    {"target": "login.username", "property": "text", "equals": "unused"},
                ).relative_to(root)
            ),
            *extra_options,
            "--json",
        ]
    )

    assert status == 2
    payload = json.loads(capsys.readouterr().out)
    assert expected_error in payload["error"]
    assert server.requests == []
    assert not output_dir.exists()


def test_fixture_key_chord_is_rejected_before_backend_dispatch(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    root, _scenario, locators, _runtime, output_dir = arrange_root(tmp_path)
    fixture = write_json(root / "fixture.json", {"state": {}, "tree": {"elements": []}})

    status = main(
        [
            "act",
            "--automation-root",
            str(root),
            "--fixture",
            str(fixture.relative_to(root)),
            "--output-dir",
            str(output_dir.relative_to(root)),
            "--locators",
            str(locators.relative_to(root)),
            "--action",
            "keyChord",
            "--key",
            "B",
            "--postcondition",
            str(
                write_json(
                    root / "postcondition.json",
                    {"target": "login.username", "property": "text", "equals": "unused"},
                ).relative_to(root)
            ),
            "--json",
        ]
    )

    assert status == 2
    assert "requires a live bridge" in json.loads(capsys.readouterr().out)["error"]
    assert not output_dir.exists()


def test_live_key_chord_rejects_wrong_window_binding_evidence(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root, _scenario, locators, _runtime, output_dir = arrange_root(tmp_path)
    server = FakeBridgeServer(response_window_binding="other-window")
    install_fake_bridge(monkeypatch, server)
    monkeypatch.setenv("RVR_LIVE_TOKEN", "secret-token")

    status = main(
        [
            "act",
            *live_options(root, output_dir),
            "--locators",
            str(locators.relative_to(root)),
            "--action",
            "keyChord",
            "--key",
            "B",
            "--postcondition",
            str(
                write_json(
                    root / "postcondition.json",
                    {"target": "login.username", "property": "text", "equals": "B"},
                ).relative_to(root)
            ),
        ]
    )

    assert status == 1
    assert [request["method"] for request in server.requests] == ["rvr.keyChord"]
    assert not output_dir.exists()


def test_live_run_preflight_rejects_placeholder_bridge_config_before_connect(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    root, scenario, locators, runtime, output_dir = arrange_root(tmp_path)
    runtime.write_text(
        """
apiVersion: runtime-validation-runner-v3/v1
kind: RuntimeConfig
metadata:
  env: live-test
bridge:
  url: ws://127.0.0.1:8765
  tokenEnv: RVR_LIVE_TOKEN
  bridgeSessionId: <bridge-session-id>
  windowBinding: window-live
evidence:
  mode: redacted-summary
""",
        encoding="utf-8",
    )
    server = FakeBridgeServer()
    install_fake_bridge(monkeypatch, server)
    monkeypatch.setenv("RVR_LIVE_TOKEN", "secret-token")

    status = main(
        [
            "run",
            "--automation-root",
            str(root),
            "--scenario",
            str(scenario.relative_to(root)),
            "--locators",
            str(locators.relative_to(root)),
            "--runtime-config",
            str(runtime.relative_to(root)),
            "--output-dir",
            str(output_dir.relative_to(root)),
            "--proof-mode",
            "live",
            "--json",
        ]
    )

    assert status == 2
    output = capsys.readouterr().out
    payload = json.loads(output)
    assert payload["files"]["runtimeConfig"] == "runtime.yaml"
    assert payload["files"]["envFile"] == ".env"
    assert payload["missing"]["runtimeConfig"] == ["bridge.bridgeSessionId"]
    assert payload["missing"]["env"] == []
    assert "<bridge-session-id>" not in output
    assert server.requests == []
    assert not output_dir.exists()


def test_live_run_preflight_rejects_placeholder_secret_before_connect(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root, scenario, locators, runtime, output_dir = arrange_root(tmp_path)
    locator_doc = yaml.safe_load(locators.read_text(encoding="utf-8"))
    scenario_doc = reviewed_scenario(locator_doc)
    scenario_doc["steps"][0] = {  # type: ignore[index]
        "action": "type",
        "target": "login.username",
        "value": {"secretRef": "LOGIN_PASSWORD"},
        "postcondition": {
            "target": "login.username",
            "property": "visible",
            "equals": True,
        },
    }
    stamp = scenario_doc["metadata"]["review"]["reviewStamp"]  # type: ignore[index]
    stamp["scenarioHash"] = _canonical_digest(_scenario_hash_payload(scenario_doc))  # type: ignore[index]
    write_yaml(scenario, scenario_doc)
    server = FakeBridgeServer()
    install_fake_bridge(monkeypatch, server)
    monkeypatch.setenv("RVR_LIVE_TOKEN", "secret-token")
    monkeypatch.setenv("RVR_TEST_LOGIN_PASSWORD", "<test-password>")

    status = main(
        [
            "run",
            *live_options(root, output_dir),
            "--scenario",
            str(scenario.relative_to(root)),
            "--locators",
            str(locators.relative_to(root)),
            "--runtime-config",
            str(runtime.relative_to(root)),
            "--proof-mode",
            "live",
        ]
    )

    assert status == 2
    assert server.requests == []
    assert not output_dir.exists()


def test_live_run_preflight_rejects_missing_log_env_before_connect(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root, scenario, locators, runtime, output_dir = arrange_root(tmp_path)
    runtime.write_text(
        """
apiVersion: runtime-validation-runner-v3/v1
kind: RuntimeConfig
metadata:
  env: live-test
evidence:
  mode: redacted-summary
  logs:
    rootEnv: RVR_MISSING_CLIENT_LOG_ROOT
    sources:
      - name: app
        path: app.log
""",
        encoding="utf-8",
    )
    server = FakeBridgeServer()
    install_fake_bridge(monkeypatch, server)
    monkeypatch.setenv("RVR_LIVE_TOKEN", "secret-token")
    monkeypatch.delenv("RVR_MISSING_CLIENT_LOG_ROOT", raising=False)

    status = main(
        [
            "run",
            *live_options(root, output_dir),
            "--scenario",
            str(scenario.relative_to(root)),
            "--locators",
            str(locators.relative_to(root)),
            "--runtime-config",
            str(runtime.relative_to(root)),
            "--proof-mode",
            "live",
        ]
    )

    assert status == 2
    assert server.requests == []
    assert not output_dir.exists()


def test_live_run_preflight_rejects_missing_log_root_before_connect(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root, scenario, locators, runtime, output_dir = arrange_root(tmp_path)
    runtime.write_text(
        """
apiVersion: runtime-validation-runner-v3/v1
kind: RuntimeConfig
metadata:
  env: live-test
evidence:
  mode: redacted-summary
  logs:
    rootEnv: RVR_CLIENT_LOG_ROOT
    sources:
      - name: app
        path: app.log
""",
        encoding="utf-8",
    )
    server = FakeBridgeServer()
    install_fake_bridge(monkeypatch, server)
    monkeypatch.setenv("RVR_LIVE_TOKEN", "secret-token")
    monkeypatch.setenv("RVR_CLIENT_LOG_ROOT", str(tmp_path / "missing-client-logs"))

    status = main(
        [
            "run",
            *live_options(root, output_dir),
            "--scenario",
            str(scenario.relative_to(root)),
            "--locators",
            str(locators.relative_to(root)),
            "--runtime-config",
            str(runtime.relative_to(root)),
            "--proof-mode",
            "live",
        ]
    )

    assert status == 1
    assert server.requests == []
    assert not output_dir.exists()


def test_live_run_preflight_rejects_output_path_escape_before_connect(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root, scenario, locators, runtime, _output_dir = arrange_root(tmp_path)
    outside_output = tmp_path / "outside-output"
    server = FakeBridgeServer()
    install_fake_bridge(monkeypatch, server)
    monkeypatch.setenv("RVR_LIVE_TOKEN", "secret-token")

    status = main(
        [
            "run",
            "--automation-root",
            str(root),
            "--bridge-url",
            "ws://127.0.0.1:8765",
            "--token-env",
            "RVR_LIVE_TOKEN",
            "--bridge-session-id",
            "session-live",
            "--window-binding",
            "window-live",
            "--output-dir",
            str(outside_output),
            "--scenario",
            str(scenario.relative_to(root)),
            "--locators",
            str(locators.relative_to(root)),
            "--runtime-config",
            str(runtime.relative_to(root)),
            "--proof-mode",
            "live",
        ]
    )

    assert status == 1
    assert server.requests == []
    assert not outside_output.exists()


def test_live_act_preflight_rejects_placeholder_secret_before_dispatch(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    root, _scenario, locators, runtime, output_dir = arrange_root(tmp_path)
    runtime_doc = yaml.safe_load(runtime.read_text(encoding="utf-8"))
    runtime_doc["envFile"] = "local.env"
    write_yaml(runtime, runtime_doc)
    server = FakeBridgeServer()
    install_fake_bridge(monkeypatch, server)
    monkeypatch.setenv("RVR_LIVE_TOKEN", "secret-token")
    monkeypatch.setenv("RVR_TEST_LOGIN_PASSWORD", "<test-password>")

    status = main(
        [
            "act",
            *live_options(root, output_dir),
            "--locators",
            str(locators.relative_to(root)),
            "--target",
            "login.username",
            "--action",
            "type",
            "--secret-ref",
            "LOGIN_PASSWORD",
            "--runtime-config",
            str(runtime.relative_to(root)),
            "--postcondition",
            str(
                write_json(
                    root / "postcondition.json",
                    {"target": "login.username", "property": "focused", "equals": False},
                ).relative_to(root)
            ),
            "--json",
        ]
    )

    assert status == 2
    payload = json.loads(capsys.readouterr().out)
    assert payload["files"]["envFile"] == "local.env"
    assert server.requests == []
    assert not output_dir.exists()


def test_live_act_preflight_rejects_output_path_escape_before_dispatch(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root, _scenario, locators, _runtime, _output_dir = arrange_root(tmp_path)
    outside_output = tmp_path / "outside-act-output"
    server = FakeBridgeServer()
    install_fake_bridge(monkeypatch, server)
    monkeypatch.setenv("RVR_LIVE_TOKEN", "secret-token")

    status = main(
        [
            "act",
            "--automation-root",
            str(root),
            "--bridge-url",
            "ws://127.0.0.1:8765",
            "--token-env",
            "RVR_LIVE_TOKEN",
            "--bridge-session-id",
            "session-live",
            "--window-binding",
            "window-live",
            "--output-dir",
            str(outside_output),
            "--locators",
            str(locators.relative_to(root)),
            "--target",
            "login.username",
            "--action",
            "focus",
        ]
    )

    assert status == 1
    assert server.requests == []
    assert not outside_output.exists()


def test_live_act_preflight_rejects_placeholder_bridge_before_dispatch(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root, _scenario, locators, _runtime, output_dir = arrange_root(tmp_path)
    server = FakeBridgeServer()
    install_fake_bridge(monkeypatch, server)
    monkeypatch.setenv("RVR_LIVE_TOKEN", "secret-token")
    options = live_options(root, output_dir)
    options[options.index("--bridge-session-id") + 1] = "<bridge-session-id>"

    status = main(
        [
            "act",
            *options,
            "--locators",
            str(locators.relative_to(root)),
            "--target",
            "login.username",
            "--action",
            "focus",
        ]
    )

    assert status == 2
    assert server.requests == []
    assert not output_dir.exists()


def test_live_run_preflight_reports_fixed_log_placeholder_before_connect(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    root, scenario, locators, runtime, output_dir = arrange_root(tmp_path)
    runtime.write_text(
        """
apiVersion: runtime-validation-runner-v3/v1
kind: RuntimeConfig
metadata:
  env: live-test
evidence:
  mode: redacted-summary
  logs:
    root: <client-log-root>
    sources:
      - name: app
        path: <app-log-path>
""",
        encoding="utf-8",
    )
    server = FakeBridgeServer()
    install_fake_bridge(monkeypatch, server)
    monkeypatch.setenv("RVR_LIVE_TOKEN", "secret-token")

    status = main(
        [
            "run",
            *live_options(root, output_dir),
            "--scenario",
            str(scenario.relative_to(root)),
            "--locators",
            str(locators.relative_to(root)),
            "--runtime-config",
            str(runtime.relative_to(root)),
            "--proof-mode",
            "live",
            "--json",
        ]
    )

    assert status == 2
    payload = json.loads(capsys.readouterr().out)
    assert payload["missing"]["runtimeConfig"] == [
        "evidence.logs.root",
        "evidence.logs.sources[0].path",
    ]
    assert server.requests == []
    assert not output_dir.exists()


def test_live_run_records_configured_log_tail_feedback(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root, scenario, locators, runtime, output_dir = arrange_root(tmp_path)
    client_log_root = tmp_path / "client-logs"
    runtime.write_text(
        """
apiVersion: runtime-validation-runner-v3/v1
kind: RuntimeConfig
metadata:
  env: live-test
envFile: .env
secrets:
  LOGIN_PASSWORD:
    env: RVR_TEST_LOGIN_PASSWORD
evidence:
  mode: redacted-summary
  logs:
    tailLines: 2
    rootEnv: RVR_CLIENT_LOG_ROOT
    sources:
      - name: app
        pathEnv: RVR_APP_LOG_PATH
      - name: rotated
        globEnv: RVR_APP_LOG_GLOB
      - name: bridge
        bridge: true
""",
        encoding="utf-8",
    )
    write_json(
        client_log_root / "client.log",
        {
            "note": "json logs are not used here",
        },
    )
    (client_log_root / "client.log").write_text(
        "\n".join(
            [
                "ignored old line",
                "login submitted",
                "password=raw-log-password token=raw-log-token",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    (client_log_root / "client-1.log").write_text(
        "\n".join(
            [
                "ignored rotated line",
                "rotated login completed",
                "api_key=raw-rotated-key",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    (root / ".env").write_text(
        "\n".join(
            [
                f"RVR_CLIENT_LOG_ROOT={client_log_root.as_posix()}",
                "RVR_APP_LOG_PATH=client.log",
                "RVR_APP_LOG_GLOB=client-*.log",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    server = FakeBridgeServer()
    install_fake_bridge(monkeypatch, server)
    monkeypatch.setenv("RVR_LIVE_TOKEN", "secret-token")

    assert main(
        [
            "run",
            *live_options(root, output_dir),
            "--scenario",
            str(scenario.relative_to(root)),
            "--locators",
            str(locators.relative_to(root)),
            "--runtime-config",
            str(runtime.relative_to(root)),
            "--proof-mode",
            "live",
        ]
    ) == 0

    run_dir = latest_run(output_dir)
    trace = read_json(run_dir / "trace.json")
    summary = read_json(run_dir / "summary.json")
    feedback_refs = [
        path
        for entry in trace["entries"]  # type: ignore[index]
        if isinstance(entry, dict)
        for path in entry.get("evidencePaths", [])
    ]
    assert feedback_refs == ["sanitized/live-feedback/step-001-click.json"]
    feedback = read_json(run_dir / feedback_refs[0])
    feedback_text = json.dumps(feedback)
    assert feedback["action"]["action"] == "click"
    assert feedback["actionResult"]["currentPage"] == "page.home"
    assert feedback["postActionState"]["currentPage"] == "page.home"
    assert feedback["postActionTree"]["page"] == "page.home"
    assert feedback["logTail"]["sources"][0]["name"] == "app"
    assert feedback["logTail"]["sources"][0]["root"] == "env:RVR_CLIENT_LOG_ROOT"
    assert feedback["logTail"]["sources"][0]["lines"] == ["[REDACTED_SECRET]", "[REDACTED_SECRET]"]
    assert feedback["logTail"]["sources"][0]["pathEnv"] == "RVR_APP_LOG_PATH"
    assert feedback["logTail"]["sources"][1]["name"] == "rotated"
    assert feedback["logTail"]["sources"][1]["root"] == "env:RVR_CLIENT_LOG_ROOT"
    assert feedback["logTail"]["sources"][1]["globEnv"] == "RVR_APP_LOG_GLOB"
    assert feedback["logTail"]["sources"][1]["files"][0]["lines"] == ["[REDACTED_SECRET]", "[REDACTED_SECRET]"]
    assert feedback["logTail"]["sources"][2]["name"] == "bridge"
    assert "raw-log-password" not in feedback_text
    assert "raw-log-token" not in feedback_text
    assert "raw-rotated-key" not in feedback_text
    assert "raw-bridge-token" not in feedback_text
    assert "sanitized/live-feedback/step-001-click.json" in summary["sanitizedArtifacts"]
    assert "rvr.logs" in [request["method"] for request in server.requests]


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (
            "Authorization: Bearer bridge-token-value",
            "Authorization: Bearer [REDACTED_SECRET]",
        ),
        (
            '{"authorization": "Bearer json-bearer-value"}',
            '{"authorization": "Bearer [REDACTED_SECRET]"}',
        ),
        ("accessToken: access-token-value", "accessToken: [REDACTED_SECRET]"),
        ('{"password": "json-password-value"}', '{"password": "[REDACTED_SECRET]"}'),
        ("secret : spaced-secret-value", "secret : [REDACTED_SECRET]"),
    ],
)
def test_inline_log_redaction_covers_common_secret_formats(raw: str, expected: str) -> None:
    assert _redact_inline_secrets(raw) == expected


def test_log_tail_bounds_bytes_for_a_single_long_line(tmp_path: Path) -> None:
    log_path = tmp_path / "client.log"
    log_path.write_text(
        "discarded-prefix" + "x" * (_TEST_MAX_LOG_TAIL_BYTES * 2) + " token=tail-secret",
        encoding="utf-8",
    )

    lines = _read_redacted_tail_lines(log_path, tail_lines=1)

    assert len(lines) == 1
    assert not lines[0].startswith("discarded-prefix")
    assert len(lines[0].encode("utf-8")) <= _TEST_MAX_LOG_TAIL_BYTES + 32
    assert "tail-secret" not in lines[0]


def test_log_glob_rejects_too_many_matching_files(tmp_path: Path) -> None:
    for index in range(_TEST_MAX_LOG_SOURCE_FILES + 1):
        (tmp_path / f"client-{index:03d}.log").write_text("ready\n", encoding="utf-8")

    with pytest.raises(RunnerError, match="matched too many files"):
        _resolve_log_glob(tmp_path, "client-*.log")


def test_log_glob_allows_no_rotated_files_yet(tmp_path: Path) -> None:
    assert _resolve_log_glob(tmp_path, "client-*.log") == []


def test_log_read_error_does_not_expose_absolute_path(tmp_path: Path) -> None:
    unreadable_path = tmp_path / "client.log"
    unreadable_path.mkdir()

    with pytest.raises(RunnerError) as exc_info:
        _read_redacted_tail_lines(unreadable_path, tail_lines=1)

    assert unreadable_path.name in str(exc_info.value)
    assert str(unreadable_path.resolve()) not in str(exc_info.value)


def test_live_condition_uses_fifteen_second_default_timeout() -> None:
    assert _live_condition_timeout_seconds({}) == 15.0


def test_live_property_wait_uses_half_second_poll_interval() -> None:
    assert _LIVE_PROPERTY_WAIT_INTERVAL_SECONDS == 0.5


def test_live_run_polls_properties_until_a_page_transition_postcondition_is_satisfied(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root, scenario, locators, runtime, output_dir = arrange_root(tmp_path)
    scenario_doc = yaml.safe_load(scenario.read_text(encoding="utf-8"))
    scenario_doc["steps"][1]["postcondition"]["timeoutMs"] = 1_000
    scenario_doc["metadata"]["review"]["reviewStamp"]["scenarioHash"] = _canonical_digest(
        _scenario_hash_payload(scenario_doc)
    )
    write_yaml(scenario, scenario_doc)
    server = FakeBridgeServer()
    server.defer_click_page_transition = True
    server.home_transition_after_property_reads = 2
    install_fake_bridge(monkeypatch, server)
    monkeypatch.setenv("RVR_LIVE_TOKEN", "secret-token")

    assert main(
        [
            "run",
            *live_options(root, output_dir),
            "--scenario",
            str(scenario.relative_to(root)),
            "--locators",
            str(locators.relative_to(root)),
            "--runtime-config",
            str(runtime.relative_to(root)),
            "--proof-mode",
            "live",
        ]
    ) == 0

    methods = [request["method"] for request in server.requests]
    assert "rvr.wait" not in methods
    assert methods.count("rvr.property") == 3
    result = read_json(latest_run(output_dir) / "result.json")
    assert result["executionStatus"] == "passed"


def test_live_run_rejects_an_invalid_condition_timeout(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root, scenario, locators, runtime, output_dir = arrange_root(tmp_path)
    scenario_doc = yaml.safe_load(scenario.read_text(encoding="utf-8"))
    scenario_doc["steps"][1]["postcondition"]["timeoutMs"] = 0
    scenario_doc["metadata"]["review"]["reviewStamp"]["scenarioHash"] = _canonical_digest(
        _scenario_hash_payload(scenario_doc)
    )
    write_yaml(scenario, scenario_doc)
    server = FakeBridgeServer()
    install_fake_bridge(monkeypatch, server)
    monkeypatch.setenv("RVR_LIVE_TOKEN", "secret-token")

    assert main(
        [
            "run",
            *live_options(root, output_dir),
            "--scenario",
            str(scenario.relative_to(root)),
            "--locators",
            str(locators.relative_to(root)),
            "--runtime-config",
            str(runtime.relative_to(root)),
            "--proof-mode",
            "live",
        ]
    ) == 1


def test_live_run_does_not_reread_a_target_after_property_poll_matches(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root, scenario, locators, runtime, output_dir = arrange_root(tmp_path)
    server = FakeBridgeServer()
    server.fail_property_after_wait = True
    install_fake_bridge(monkeypatch, server)
    monkeypatch.setenv("RVR_LIVE_TOKEN", "secret-token")

    assert main(
        [
            "run",
            *live_options(root, output_dir),
            "--scenario",
            str(scenario.relative_to(root)),
            "--locators",
            str(locators.relative_to(root)),
            "--runtime-config",
            str(runtime.relative_to(root)),
            "--proof-mode",
            "live",
        ]
    ) == 0

    methods = [request["method"] for request in server.requests]
    assert "rvr.wait" not in methods
    assert methods.count("rvr.property") == 2


def test_live_run_treats_a_missing_target_as_not_visible(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root, scenario, locators, runtime, output_dir = arrange_root(tmp_path)
    scenario_doc = yaml.safe_load(scenario.read_text(encoding="utf-8"))
    scenario_doc["steps"][1]["postcondition"]["equals"] = False
    scenario_doc["metadata"]["review"]["reviewStamp"]["scenarioHash"] = _canonical_digest(
        _scenario_hash_payload(scenario_doc)
    )
    write_yaml(scenario, scenario_doc)
    server = FakeBridgeServer()
    server.fail_property_after_wait = True
    server.home_property_reads = 1
    install_fake_bridge(monkeypatch, server)
    monkeypatch.setenv("RVR_LIVE_TOKEN", "secret-token")

    assert main(
        [
            "run",
            *live_options(root, output_dir),
            "--scenario",
            str(scenario.relative_to(root)),
            "--locators",
            str(locators.relative_to(root)),
            "--runtime-config",
            str(runtime.relative_to(root)),
            "--proof-mode",
            "live",
        ]
    ) == 0

    methods = [request["method"] for request in server.requests]
    assert "rvr.wait" not in methods
    assert methods.count("rvr.property") == 2


def test_live_run_preserves_mutation_feedback_when_postcondition_fails(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root, scenario, locators, runtime, output_dir = arrange_root(tmp_path)
    server = FakeBridgeServer()
    install_fake_bridge(monkeypatch, server)
    monkeypatch.setenv("RVR_LIVE_TOKEN", "secret-token")

    original_property = server._property

    def fail_property(locator: dict[str, Any], name: str) -> Any:
        if locator.get("testId") == "page.home" and name == "visible":
            return False
        return original_property(locator, name)

    monkeypatch.setattr(server, "_property", fail_property)

    status = main(
        [
            "run",
            *live_options(root, output_dir),
            "--scenario",
            str(scenario.relative_to(root)),
            "--locators",
            str(locators.relative_to(root)),
            "--runtime-config",
            str(runtime.relative_to(root)),
            "--proof-mode",
            "live",
        ]
    )

    assert status == 1
    run_dir = latest_run(output_dir)
    result = read_json(run_dir / "result.json")
    trace = read_json(run_dir / "trace.json")
    feedback = read_json(run_dir / "sanitized" / "live-feedback" / "step-001-click.json")
    assert result["executionStatus"] == "failed"
    assert result["releaseReady"] is False
    assert isinstance(result["error"], str)
    assert trace["status"] == "failed"
    assert feedback["action"]["action"] == "click"
    assert feedback["postActionState"]["currentPage"] == "page.home"


def test_live_run_rejects_cleanup_delete_before_release_ready(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root, scenario, locators, runtime, output_dir = arrange_root(tmp_path)
    locator_doc = yaml.safe_load(locators.read_text(encoding="utf-8"))
    write_yaml(scenario, reviewed_scenario_with_cleanup(locator_doc))
    server = FakeBridgeServer()
    install_fake_bridge(monkeypatch, server)
    monkeypatch.setenv("RVR_LIVE_TOKEN", "secret-token")

    status = main(
        [
            "run",
            *live_options(root, output_dir),
            "--scenario",
            str(scenario.relative_to(root)),
            "--locators",
            str(locators.relative_to(root)),
            "--runtime-config",
            str(runtime.relative_to(root)),
            "--proof-mode",
            "live",
        ]
    )

    assert status == 2
    assert server.requests == []
    assert not output_dir.exists()


def test_live_backend_rejects_missing_token_env_before_connect(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root, _scenario, _locators, _runtime, output_dir = arrange_root(tmp_path)
    server = FakeBridgeServer()
    install_fake_bridge(monkeypatch, server)
    monkeypatch.delenv("RVR_LIVE_TOKEN", raising=False)

    status = main(["observe", *live_options(root, output_dir)])

    assert status == 1
    assert server.requests == []
    assert not output_dir.exists()


def test_live_backend_requires_bridge_session_id(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root, _scenario, _locators, _runtime, output_dir = arrange_root(tmp_path)
    server = FakeBridgeServer()
    install_fake_bridge(monkeypatch, server)
    monkeypatch.setenv("RVR_LIVE_TOKEN", "secret-token")
    options = live_options(root, output_dir)
    options[options.index("--bridge-session-id") + 1] = ""

    status = main(["observe", *options])

    assert status == 1
    assert server.requests == []
    assert not output_dir.exists()


def test_live_backend_requires_window_binding(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root, _scenario, _locators, _runtime, output_dir = arrange_root(tmp_path)
    server = FakeBridgeServer()
    install_fake_bridge(monkeypatch, server)
    monkeypatch.setenv("RVR_LIVE_TOKEN", "secret-token")
    options = live_options(root, output_dir)
    options[options.index("--window-binding") + 1] = ""

    status = main(["observe", *options])

    assert status == 1
    assert server.requests == []
    assert not output_dir.exists()


def test_live_backend_rejects_non_loopback_url(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root, _scenario, _locators, _runtime, output_dir = arrange_root(tmp_path)
    server = FakeBridgeServer()
    install_fake_bridge(monkeypatch, server)
    monkeypatch.setenv("RVR_LIVE_TOKEN", "secret-token")
    options = live_options(root, output_dir)
    options[options.index("--bridge-url") + 1] = "ws://example.com:8765"

    status = main(["observe", *options])

    assert status == 1
    assert server.requests == []
    assert not output_dir.exists()


def test_live_backend_rejects_stale_session_response(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root, _scenario, _locators, _runtime, output_dir = arrange_root(tmp_path)
    server = FakeBridgeServer(response_session_id="session-stale")
    install_fake_bridge(monkeypatch, server)
    monkeypatch.setenv("RVR_LIVE_TOKEN", "secret-token")

    status = main(["observe", *live_options(root, output_dir)])

    assert status == 1
    assert [request["method"] for request in server.requests] == ["rvr.state"]
    assert not output_dir.exists()


def test_live_backend_rejects_wrong_window_response(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root, _scenario, _locators, _runtime, output_dir = arrange_root(tmp_path)
    server = FakeBridgeServer(response_window_binding="window-wrong")
    install_fake_bridge(monkeypatch, server)
    monkeypatch.setenv("RVR_LIVE_TOKEN", "secret-token")

    status = main(["observe", *live_options(root, output_dir)])

    assert status == 1
    assert [request["method"] for request in server.requests] == ["rvr.state"]
    assert not output_dir.exists()
