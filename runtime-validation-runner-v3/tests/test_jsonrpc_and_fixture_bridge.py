from __future__ import annotations

import json
import sys
import types

import pytest

from rvr_v3.bridge_client import BridgeClient, _websocket_transport_factory
from rvr_v3.fixture_bridge import FixtureBridge
from rvr_v3.jsonrpc import (
    ERROR_PRECONDITION_FAILED,
    ERROR_SECURITY_DENIED,
    ERROR_INVALID_REQUEST,
    ERROR_TARGET_AMBIGUOUS,
    ERROR_TARGET_NOT_FOUND,
    ERROR_UNSUPPORTED_ACTION,
    ERROR_WAIT_CONDITION_FAILED,
    JsonRpcError,
    make_error,
    make_event,
    make_request,
    make_success,
    validate_request_message,
    validate_response_message,
)


class MemoryTransport:
    def __init__(self, responses: list[dict[str, object] | str]) -> None:
        self.responses = responses
        self.sent: list[str] = []
        self.closed = False

    async def send(self, message: str) -> None:
        self.sent.append(message)

    async def recv(self) -> str:
        response = self.responses.pop(0)
        if isinstance(response, str):
            return response
        return json.dumps(response)

    async def close(self) -> None:
        self.closed = True


class RaisingTransport(MemoryTransport):
    def __init__(self, *, recv_error: Exception | None = None, close_error: Exception | None = None) -> None:
        super().__init__([])
        self.recv_error = recv_error
        self.close_error = close_error

    async def recv(self) -> str:
        if self.recv_error is not None:
            raise self.recv_error
        return await super().recv()

    async def close(self) -> None:
        self.closed = True
        if self.close_error is not None:
            raise self.close_error


class MemoryTransportFactory:
    def __init__(self, responses: list[dict[str, object] | str]) -> None:
        self.responses = responses
        self.calls: list[dict[str, object]] = []
        self.transport: MemoryTransport | None = None

    async def __call__(self, url: str, headers: dict[str, str]) -> MemoryTransport:
        self.calls.append({"url": url, "headers": headers})
        self.transport = MemoryTransport(self.responses)
        return self.transport


class StaticTransportFactory:
    def __init__(self, transport: MemoryTransport) -> None:
        self.transport = transport

    async def __call__(self, url: str, headers: dict[str, str]) -> MemoryTransport:
        return self.transport


def fixture_payload() -> dict[str, object]:
    return {
        "page": "login",
        "state": {"mode": "locked", "attempts": 0},
        "targets": [
            {
                "testId": "page.login",
                "role": "page",
                "page": "login",
                "visible": True,
            },
            {
                "testId": "login.submit",
                "role": "button",
                "name": "Submit",
                "page": "login",
                "bounds": {"x": 10, "y": 20, "width": 100, "height": 30},
                "enabled": True,
                "visible": True,
                "onClick": {"state": {"mode": "submitted"}},
            },
            {
                "testId": "login.pin",
                "role": "input",
                "name": "PIN",
                "page": "login",
                "bounds": {"x": 10, "y": 60, "width": 120, "height": 30},
                "enabled": True,
                "visible": True,
            },
            {
                "testId": "profile.submit",
                "role": "button",
                "name": "Submit",
                "page": "profile",
                "bounds": {"x": 10, "y": 20, "width": 100, "height": 30},
                "enabled": True,
                "visible": True,
            },
        ],
    }


def test_jsonrpc_request_success_error_and_event_shapes() -> None:
    request = make_request("rvr.find", {"target": "login.submit"}, request_id="req-1")
    success = make_success("req-1", {"testId": "login.submit"})
    error = make_error("req-1", ERROR_TARGET_NOT_FOUND, "Target not found", {"target": "missing"})
    event = make_event("rvr.stateChanged", {"mode": "submitted"})

    assert request == {
        "jsonrpc": "2.0",
        "id": "req-1",
        "method": "rvr.find",
        "params": {"target": "login.submit"},
    }
    assert success == {
        "jsonrpc": "2.0",
        "id": "req-1",
        "result": {"testId": "login.submit"},
    }
    assert error == {
        "jsonrpc": "2.0",
        "id": "req-1",
        "error": {
            "code": ERROR_TARGET_NOT_FOUND,
            "message": "Target not found",
            "data": {"target": "missing"},
        },
    }
    assert event == {
        "jsonrpc": "2.0",
        "method": "rvr.stateChanged",
        "params": {"mode": "submitted"},
    }


def test_error_codes_use_reserved_v3_ranges() -> None:
    assert ERROR_INVALID_REQUEST == -32600
    assert ERROR_TARGET_NOT_FOUND == -32010
    assert ERROR_TARGET_AMBIGUOUS == -32011
    assert -32019 <= ERROR_TARGET_NOT_FOUND <= -32010
    assert -32019 <= ERROR_TARGET_AMBIGUOUS <= -32010
    assert ERROR_PRECONDITION_FAILED == -32020
    assert -32029 <= ERROR_PRECONDITION_FAILED <= -32020
    assert ERROR_UNSUPPORTED_ACTION == -32030
    assert -32039 <= ERROR_UNSUPPORTED_ACTION <= -32030
    assert ERROR_WAIT_CONDITION_FAILED == -32040
    assert -32049 <= ERROR_WAIT_CONDITION_FAILED <= -32040
    assert ERROR_SECURITY_DENIED == -32050
    assert -32059 <= ERROR_SECURITY_DENIED <= -32050


@pytest.mark.parametrize("request_id", (True, False))
def test_jsonrpc_request_rejects_bool_ids(request_id: bool) -> None:
    with pytest.raises(JsonRpcError) as exc_info:
        make_request("rvr.find", {"target": "login.submit"}, request_id=request_id)

    assert exc_info.value.code == ERROR_INVALID_REQUEST
    assert "id" in exc_info.value.message


def test_jsonrpc_success_rejects_notification_id() -> None:
    with pytest.raises(JsonRpcError) as exc_info:
        make_success(None, {"ok": True})

    assert exc_info.value.code == ERROR_INVALID_REQUEST
    assert "id" in exc_info.value.message


@pytest.mark.parametrize(
    "message",
    (
        [],
        [{"jsonrpc": "2.0", "method": "rvr.find", "id": "req-1"}],
        "not-object",
        {"jsonrpc": "2.0", "id": "req-1"},
        {"method": "rvr.find", "id": "req-1"},
    ),
)
def test_jsonrpc_request_validator_rejects_invalid_message_boundaries(message: object) -> None:
    with pytest.raises(JsonRpcError) as exc_info:
        validate_request_message(message)

    assert exc_info.value.code == ERROR_INVALID_REQUEST


def test_jsonrpc_response_validator_allows_none_id_only_for_error_response() -> None:
    error = make_error(None, ERROR_INVALID_REQUEST, "Invalid Request")

    assert validate_response_message(error) == error

    with pytest.raises(JsonRpcError) as exc_info:
        validate_response_message({"jsonrpc": "2.0", "id": None, "result": {"ok": True}})

    assert exc_info.value.code == ERROR_INVALID_REQUEST
    assert "id" in exc_info.value.message


def test_find_missing_target_raises_target_not_found() -> None:
    bridge = FixtureBridge(fixture_payload())

    with pytest.raises(JsonRpcError) as exc_info:
        bridge.find({"testId": "missing.target", "page": "login"})

    assert exc_info.value.code == ERROR_TARGET_NOT_FOUND
    assert "missing.target" in exc_info.value.message


def test_find_duplicate_visible_targets_raises_target_ambiguous() -> None:
    payload = fixture_payload()
    payload["targets"].append(
        {
            "testId": "login.submit.secondary",
            "role": "button",
            "name": "Submit",
            "page": "login",
            "visible": True,
        }
    )
    bridge = FixtureBridge(payload)

    with pytest.raises(JsonRpcError) as exc_info:
        bridge.find({"role": "button", "name": "Submit", "page": "login"})

    assert exc_info.value.code == ERROR_TARGET_AMBIGUOUS
    assert exc_info.value.data == {"matches": ["login.submit", "login.submit.secondary"]}


def test_find_ignores_hidden_duplicates() -> None:
    payload = fixture_payload()
    payload["targets"].append(
        {
            "testId": "login.submit.hidden",
            "role": "button",
            "name": "Submit",
            "page": "login",
            "visible": False,
        }
    )
    bridge = FixtureBridge(payload)

    target = bridge.find({"role": "button", "name": "Submit", "page": "login"})

    assert target["testId"] == "login.submit"


def test_find_rejects_wrong_page() -> None:
    bridge = FixtureBridge(fixture_payload())

    with pytest.raises(JsonRpcError) as exc_info:
        bridge.find({"testId": "profile.submit", "page": "login"})

    assert exc_info.value.code == ERROR_TARGET_NOT_FOUND


def test_caller_cannot_override_fixture_current_page_scope() -> None:
    payload = fixture_payload()
    payload["page"] = "page.login"
    payload["state"] = {"currentPage": "page.login"}
    payload["targets"][3] = {
        **payload["targets"][3],
        "page": "page.profile",
        "testId": "profile.submit",
    }
    bridge = FixtureBridge(payload)

    with pytest.raises(JsonRpcError) as exc_info:
        bridge.click({"testId": "profile.submit", "page": "page.profile"})

    assert exc_info.value.code == ERROR_TARGET_NOT_FOUND


def test_fixture_click_changes_declared_state() -> None:
    bridge = FixtureBridge(fixture_payload())

    bridge.click({"testId": "login.submit", "page": "login"})

    assert bridge.state() == {"mode": "submitted", "attempts": 0}
    assert bridge.actions == [
        {
            "action": "click",
            "target": "login.submit",
        }
    ]


def test_fixture_click_allows_interactive_panel_surface() -> None:
    payload = fixture_payload()
    payload["targets"].append(
        {
            "testId": "video.surface",
            "role": "panel",
            "page": "login",
            "bounds": {"x": 10, "y": 100, "width": 240, "height": 160},
            "enabled": True,
            "visible": True,
            "onClick": {"state": {"mode": "surface-activated"}},
        }
    )
    bridge = FixtureBridge(payload)

    bridge.click({"testId": "video.surface", "page": "login"})

    assert bridge.state()["mode"] == "surface-activated"


def test_fixture_click_applies_declared_cross_target_effect() -> None:
    payload = fixture_payload()
    payload["targets"][1]["onClick"] = {
        "effects": [
            {
                "target": {"testId": "login.pin", "role": "input", "page": "login"},
                "set": {"visible": False},
            }
        ]
    }
    bridge = FixtureBridge(payload)

    bridge.click({"testId": "login.submit", "page": "login"})

    assert bridge.property_for_assertion({"testId": "login.pin", "page": "login"}, "visible") is False


def test_fixture_click_toggles_declared_cross_target_boolean_effect() -> None:
    payload = fixture_payload()
    payload["targets"][2]["visible"] = False
    payload["targets"][1]["onClick"] = {
        "effects": [
            {
                "target": {"testId": "login.pin", "role": "input", "page": "login"},
                "set": {"visible": "$toggle"},
            }
        ]
    }
    bridge = FixtureBridge(payload)

    bridge.click({"testId": "login.submit", "page": "login"})
    assert bridge.property_for_assertion({"testId": "login.pin", "page": "login"}, "visible") is True

    bridge.click({"testId": "login.submit", "page": "login"})
    assert bridge.property_for_assertion({"testId": "login.pin", "page": "login"}, "visible") is False


def test_fixture_effect_toggle_rejects_non_boolean_target_property() -> None:
    payload = fixture_payload()
    payload["targets"][2]["currentIndex"] = 0
    payload["targets"][1]["onClick"] = {
        "effects": [
            {
                "target": {"testId": "login.pin", "role": "input", "page": "login"},
                "set": {"currentIndex": "$toggle"},
            }
        ]
    }

    with pytest.raises(JsonRpcError, match="toggle requires boolean target property"):
        FixtureBridge(payload)


def test_fixture_effect_target_is_validated_before_actions() -> None:
    payload = fixture_payload()
    payload["targets"][1]["onClick"] = {
        "state": {"mode": "submitted"},
        "effects": [
            {
                "target": {"testId": "missing.target", "page": "login"},
                "set": {"visible": False},
            }
        ],
    }
    with pytest.raises(JsonRpcError):
        FixtureBridge(payload)


def test_fixture_right_click_changes_declared_state() -> None:
    payload = fixture_payload()
    payload["targets"][1]["onRightClick"] = {"state": {"mode": "context-menu"}}
    bridge = FixtureBridge(payload)

    bridge.right_click({"testId": "login.submit", "page": "login"})

    assert bridge.state() == {"mode": "context-menu", "attempts": 0}
    assert bridge.actions == [
        {
            "action": "rightClick",
            "target": "login.submit",
        }
    ]


def test_fixture_double_click_changes_declared_state() -> None:
    payload = fixture_payload()
    payload["targets"][1]["onDoubleClick"] = {"state": {"mode": "opened"}}
    bridge = FixtureBridge(payload)

    bridge.double_click({"testId": "login.submit", "page": "login"})

    assert bridge.state() == {"mode": "opened", "attempts": 0}
    assert bridge.actions == [
        {
            "action": "doubleClick",
            "target": "login.submit",
        }
    ]


def test_fixture_type_records_redacted_secret_marker_not_secret_value() -> None:
    bridge = FixtureBridge(fixture_payload())

    bridge.type({"testId": "login.pin", "page": "login"}, "123456", secret=True)

    assert bridge.actions == [
        {
            "action": "type",
            "target": "login.pin",
            "value": "[REDACTED_SECRET]",
            "secret": True,
        }
    ]
    assert "123456" not in repr(bridge.actions)
    assert "123456" not in json.dumps(bridge.actions, sort_keys=True)


def test_fixture_type_redacts_sensitive_target_even_without_secret_flag() -> None:
    payload = fixture_payload()
    payload["targets"].append(
        {
            "testId": "login.password",
            "role": "password",
            "page": "login",
            "visible": True,
            "enabled": True,
            "sensitive": True,
            "bounds": {"x": 10, "y": 100, "width": 120, "height": 30},
        }
    )
    bridge = FixtureBridge(payload)

    bridge.type({"testId": "login.password", "page": "login"}, "raw-password", secret=False)

    assert bridge.actions == [
        {
            "action": "type",
            "target": "login.password",
            "value": "[REDACTED_SECRET]",
            "secret": True,
        }
    ]
    assert "raw-password" not in repr(bridge.actions)
    assert "raw-password" not in json.dumps(bridge.actions, sort_keys=True)


def test_tree_returns_page_metadata_and_elements_shape() -> None:
    bridge = FixtureBridge(fixture_payload())

    tree = bridge.tree()

    assert tree["page"] == "login"
    assert isinstance(tree["elements"], list)
    assert tree["elements"][0]["testId"] == "page.login"


def test_external_returns_are_deep_copied() -> None:
    payload = fixture_payload()
    payload["state"] = {
        "mode": "locked",
        "attempts": 0,
        "nested": {"safe": True},
    }
    bridge = FixtureBridge(payload)

    state = bridge.state()
    state["nested"]["safe"] = False

    tree = bridge.tree()
    tree["elements"][1]["bounds"]["x"] = 999

    found = bridge.find({"testId": "login.submit", "page": "login"})
    found["bounds"]["x"] = 888

    bounds = bridge.property({"testId": "login.submit", "page": "login"}, "bounds")
    bounds["x"] = 777

    assert bridge.state()["nested"]["safe"] is True
    assert bridge.tree()["elements"][1]["bounds"]["x"] == 10
    assert bridge.find({"testId": "login.submit", "page": "login"})["bounds"]["x"] == 10
    assert bridge.property({"testId": "login.submit", "page": "login"}, "bounds")["x"] == 10


def test_property_allows_safe_property_names() -> None:
    bridge = FixtureBridge(fixture_payload())

    assert bridge.property({"testId": "login.submit", "page": "login"}, "visible") is True
    assert bridge.property({"testId": "login.submit", "page": "login"}, "bounds") == {
        "x": 10,
        "y": 20,
        "width": 100,
        "height": 30,
    }


def test_property_allows_focused_without_exposing_sensitive_values() -> None:
    payload = fixture_payload()
    payload["targets"][2] = {
        **payload["targets"][2],
        "focused": True,
        "sensitive": True,
        "value": "123456",
        "text": "PIN text",
    }
    bridge = FixtureBridge(payload)

    assert bridge.property({"testId": "login.pin", "page": "login"}, "focused") is True
    for property_name in ("text", "value"):
        with pytest.raises(JsonRpcError) as exc_info:
            bridge.property({"testId": "login.pin", "page": "login"}, property_name)

        assert exc_info.value.code == ERROR_SECURITY_DENIED


def test_property_rejects_non_allowlisted_property() -> None:
    bridge = FixtureBridge(fixture_payload())

    with pytest.raises(JsonRpcError) as exc_info:
        bridge.property({"testId": "login.submit", "page": "login"}, "objectName")

    assert exc_info.value.code == ERROR_UNSUPPORTED_ACTION
    assert "property" in exc_info.value.message


@pytest.mark.parametrize(
    ("role", "sensitive"),
    (
        ("password", False),
        ("token", False),
        ("account", False),
        ("secure-edit", False),
        ("input", True),
    ),
)
def test_property_rejects_sensitive_text_and_value(role: str, sensitive: bool) -> None:
    payload = fixture_payload()
    payload["targets"].append(
        {
            "testId": f"login.{role}",
            "role": role,
            "page": "login",
            "visible": True,
            "enabled": True,
            "sensitive": sensitive,
            "text": "secret text",
            "value": "secret value",
            "bounds": {"x": 10, "y": 100, "width": 120, "height": 30},
        }
    )
    bridge = FixtureBridge(payload)

    for property_name in ("text", "value"):
        with pytest.raises(JsonRpcError) as exc_info:
            bridge.property({"testId": f"login.{role}", "page": "login"}, property_name)

        assert exc_info.value.code == ERROR_SECURITY_DENIED


def test_fixture_rejects_disabled_action_target() -> None:
    payload = fixture_payload()
    payload["targets"][1] = {**payload["targets"][1], "enabled": False}
    bridge = FixtureBridge(payload)

    with pytest.raises(JsonRpcError) as exc_info:
        bridge.click({"testId": "login.submit", "page": "login"})

    assert exc_info.value.code == ERROR_PRECONDITION_FAILED
    assert "enabled" in exc_info.value.message


def test_fixture_rejects_action_target_outside_bound_window() -> None:
    payload = fixture_payload()
    payload["state"] = {
        "mode": "locked",
        "activeWindowBounds": {"x": 0, "y": 0, "width": 80, "height": 80},
    }
    bridge = FixtureBridge(payload)

    with pytest.raises(JsonRpcError) as exc_info:
        bridge.click({"testId": "login.submit", "page": "login"})

    assert exc_info.value.code == ERROR_PRECONDITION_FAILED
    assert "bound window" in exc_info.value.message


def test_fixture_rejects_action_target_with_missing_bounds_when_window_is_bound() -> None:
    payload = fixture_payload()
    payload["state"] = {
        "mode": "locked",
        "windowBounds": {"x": 0, "y": 0, "width": 300, "height": 300},
    }
    payload["targets"][1] = {
        key: value
        for key, value in payload["targets"][1].items()
        if key != "bounds"
    }
    bridge = FixtureBridge(payload)

    with pytest.raises(JsonRpcError) as exc_info:
        bridge.click({"testId": "login.submit", "page": "login"})

    assert exc_info.value.code == ERROR_PRECONDITION_FAILED
    assert "bounds" in exc_info.value.message


def test_wait_succeeds_for_matching_target_property_equals_condition() -> None:
    bridge = FixtureBridge(fixture_payload())

    result = bridge.wait(
        {
            "target": {"testId": "login.submit", "page": "login"},
            "property": "visible",
            "equals": True,
        }
    )

    assert result == {"mode": "locked", "attempts": 0}
    assert bridge.actions == [
        {
            "action": "wait",
            "condition": {
                "target": {"testId": "login.submit", "page": "login"},
                "property": "visible",
                "equals": True,
            },
        }
    ]


def test_wait_action_record_is_immutable_snapshot_of_nested_condition() -> None:
    bridge = FixtureBridge(fixture_payload())
    condition = {
        "target": {"testId": "login.submit", "page": "login"},
        "property": "visible",
        "equals": True,
    }

    bridge.wait(condition)
    condition["target"]["testId"] = "tampered"

    assert bridge.actions[0]["condition"]["target"]["testId"] == "login.submit"


def test_wait_fails_for_unsatisfied_target_property_equals_condition() -> None:
    bridge = FixtureBridge(fixture_payload())

    with pytest.raises(JsonRpcError) as exc_info:
        bridge.wait(
            {
                "target": {"testId": "login.submit", "page": "login"},
                "property": "visible",
                "equals": False,
            }
        )

    assert exc_info.value.code == ERROR_WAIT_CONDITION_FAILED
    assert "Wait condition not satisfied" in exc_info.value.message


def test_wait_propagates_ambiguous_target_resolution_error() -> None:
    payload = fixture_payload()
    payload["targets"].append(
        {
            "testId": "login.submit.secondary",
            "role": "button",
            "name": "Submit",
            "page": "login",
            "visible": True,
        }
    )
    bridge = FixtureBridge(payload)

    with pytest.raises(JsonRpcError) as exc_info:
        bridge.wait(
            {
                "target": {"role": "button", "name": "Submit", "page": "login"},
                "property": "visible",
                "equals": True,
            }
        )

    assert exc_info.value.code == ERROR_TARGET_AMBIGUOUS
    assert exc_info.value.data == {"matches": ["login.submit", "login.submit.secondary"]}


@pytest.mark.parametrize(
    "condition",
    (
        {},
        {"property": "visible", "equals": True},
        {"target": {"testId": "login.submit", "page": "login"}, "equals": True},
        {"target": {"testId": "login.submit", "page": "login"}, "property": "visible"},
        {"target": "login.submit", "property": "visible", "equals": True},
        {"target": {"testId": "login.submit", "page": "login"}, "property": 1, "equals": True},
    ),
)
def test_wait_rejects_malformed_or_incomplete_conditions(condition: dict[str, object]) -> None:
    bridge = FixtureBridge(fixture_payload())

    with pytest.raises(JsonRpcError) as exc_info:
        bridge.wait(condition)

    assert exc_info.value.code == ERROR_WAIT_CONDITION_FAILED
    assert "wait condition" in exc_info.value.message


def test_fixture_rejects_disallowed_action_for_role() -> None:
    bridge = FixtureBridge(fixture_payload())

    with pytest.raises(JsonRpcError) as exc_info:
        bridge.type({"testId": "login.submit", "page": "login"}, "not allowed")

    assert exc_info.value.code == ERROR_UNSUPPORTED_ACTION
    assert "type" in exc_info.value.message
    assert "button" in exc_info.value.message


@pytest.mark.parametrize(
    "url",
    (
        "ws://localhost:19001",
        "ws://127.0.0.2:19001",
        "ws://0.0.0.0:19001",
        "wss://127.0.0.1:19001",
        "ws://user@127.0.0.1:19001",
        "ws://127.0.0.1:19001/",
        "ws://127.0.0.1:19001/bridge",
        "ws://127.0.0.1:19001?debug=true",
        "ws://127.0.0.1:19001#bridge",
    ),
)
def test_bridge_client_rejects_non_loopback_url(monkeypatch: pytest.MonkeyPatch, url: str) -> None:
    monkeypatch.setenv("RVR_BRIDGE_TOKEN", "token-1")

    with pytest.raises(JsonRpcError) as exc_info:
        BridgeClient(
            url,
            token_env="RVR_BRIDGE_TOKEN",
            bridge_session_id="session-1",
            window_binding="window-1",
            transport_factory=MemoryTransportFactory([]),
        )

    assert exc_info.value.code == ERROR_SECURITY_DENIED
    assert "loopback" in exc_info.value.message


def test_bridge_client_requires_token(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("RVR_BRIDGE_TOKEN", raising=False)

    with pytest.raises(JsonRpcError) as exc_info:
        BridgeClient(
            "ws://127.0.0.1:19001",
            token_env="RVR_BRIDGE_TOKEN",
            bridge_session_id="session-1",
            window_binding="window-1",
            transport_factory=MemoryTransportFactory([]),
        )

    assert exc_info.value.code == ERROR_SECURITY_DENIED
    assert "token" in exc_info.value.message


@pytest.mark.asyncio
async def test_bridge_client_sends_authorization_header(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RVR_BRIDGE_TOKEN", "token-1")
    factory = MemoryTransportFactory([
        make_success("req-1", {"bridgeSessionId": "session-1", "windowBinding": "window-1", "ok": True}),
    ])
    client = BridgeClient(
        "ws://127.0.0.1:19001",
        token_env="RVR_BRIDGE_TOKEN",
        bridge_session_id="session-1",
        window_binding="window-1",
        transport_factory=factory,
    )

    await client.call("rvr.click", {"target": {"testId": "login.submit"}}, request_id="req-1")

    assert factory.calls == [
        {
            "url": "ws://127.0.0.1:19001",
            "headers": {"Authorization": "Bearer token-1"},
        }
    ]
    assert factory.transport is not None
    sent = json.loads(factory.transport.sent[0])
    assert sent["params"]["bridgeSessionId"] == "session-1"
    assert sent["params"]["windowBinding"] == "window-1"
    assert factory.transport.closed is True


@pytest.mark.asyncio
async def test_bridge_client_rejects_error_response(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RVR_BRIDGE_TOKEN", "token-1")
    client = BridgeClient(
        "ws://[::1]:19001",
        token_env="RVR_BRIDGE_TOKEN",
        bridge_session_id="session-1",
        window_binding="window-1",
        transport_factory=MemoryTransportFactory([
            make_error("req-1", ERROR_PRECONDITION_FAILED, "Target disabled", {"target": "login.submit"}),
        ]),
    )

    with pytest.raises(JsonRpcError) as exc_info:
        await client.call("rvr.click", {"target": {"testId": "login.submit"}}, request_id="req-1")

    assert exc_info.value.code == ERROR_PRECONDITION_FAILED
    assert exc_info.value.message == "Target disabled"
    assert exc_info.value.data == {"target": "login.submit"}


@pytest.mark.asyncio
async def test_bridge_client_preserves_jsonrpc_request_id(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RVR_BRIDGE_TOKEN", "token-1")
    factory = MemoryTransportFactory([
        make_success(
            "client-request-7",
            {"bridgeSessionId": "session-1", "windowBinding": "window-1", "ok": True},
        ),
    ])
    client = BridgeClient(
        "ws://127.0.0.1:19001",
        token_env="RVR_BRIDGE_TOKEN",
        bridge_session_id="session-1",
        window_binding="window-1",
        transport_factory=factory,
    )

    result = await client.call("rvr.state", request_id="client-request-7")

    assert result["ok"] is True
    assert factory.transport is not None
    sent = json.loads(factory.transport.sent[0])
    assert sent["id"] == "client-request-7"
    assert factory.transport.closed is True


@pytest.mark.asyncio
async def test_bridge_client_action_methods_match_bridge_backend_shape(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RVR_BRIDGE_TOKEN", "token-1")
    factory = MemoryTransportFactory([
        make_success(1, {"bridgeSessionId": "session-1", "windowBinding": "window-1", "currentPage": "login"}),
    ])
    client = BridgeClient(
        "ws://127.0.0.1:19001",
        token_env="RVR_BRIDGE_TOKEN",
        bridge_session_id="session-1",
        window_binding="window-1",
        transport_factory=factory,
    )

    result = await client.click({"testId": "login.submit"})

    assert result["currentPage"] == "login"
    assert factory.transport is not None
    sent = json.loads(factory.transport.sent[0])
    assert sent["method"] == "rvr.click"
    assert sent["params"] == {
        "locator": {"testId": "login.submit"},
        "bridgeSessionId": "session-1",
        "windowBinding": "window-1",
    }


@pytest.mark.asyncio
async def test_bridge_client_drag_sends_delta_payload(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RVR_BRIDGE_TOKEN", "token-1")
    factory = MemoryTransportFactory([
        make_success(1, {"bridgeSessionId": "session-1", "windowBinding": "window-1", "ok": True}),
    ])
    client = BridgeClient(
        "ws://127.0.0.1:19001",
        token_env="RVR_BRIDGE_TOKEN",
        bridge_session_id="session-1",
        window_binding="window-1",
        transport_factory=factory,
    )

    result = await client.drag({"testId": "captcha.slider.handle"}, delta_x=120, delta_y=0)

    assert result["ok"] is True
    assert factory.transport is not None
    sent = json.loads(factory.transport.sent[0])
    assert sent["method"] == "rvr.drag"
    assert sent["params"] == {
        "locator": {"testId": "captcha.slider.handle"},
        "deltaX": 120,
        "deltaY": 0,
        "bridgeSessionId": "session-1",
        "windowBinding": "window-1",
    }


@pytest.mark.parametrize(
    ("method_name", "bridge_method"),
    (
        ("right_click", "rvr.rightClick"),
        ("double_click", "rvr.doubleClick"),
    ),
)
@pytest.mark.asyncio
async def test_bridge_client_extended_pointer_methods_match_bridge_backend_shape(
    monkeypatch: pytest.MonkeyPatch,
    method_name: str,
    bridge_method: str,
) -> None:
    monkeypatch.setenv("RVR_BRIDGE_TOKEN", "token-1")
    factory = MemoryTransportFactory([
        make_success(1, {"bridgeSessionId": "session-1", "windowBinding": "window-1", "ok": True}),
    ])
    client = BridgeClient(
        "ws://127.0.0.1:19001",
        token_env="RVR_BRIDGE_TOKEN",
        bridge_session_id="session-1",
        window_binding="window-1",
        transport_factory=factory,
    )

    result = await getattr(client, method_name)({"testId": "device.tree.node.first"})

    assert result["ok"] is True
    assert factory.transport is not None
    sent = json.loads(factory.transport.sent[0])
    assert sent["method"] == bridge_method
    assert sent["params"] == {
        "locator": {"testId": "device.tree.node.first"},
        "bridgeSessionId": "session-1",
        "windowBinding": "window-1",
    }


@pytest.mark.asyncio
async def test_bridge_client_rejects_mismatched_response_id(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RVR_BRIDGE_TOKEN", "token-1")
    factory = MemoryTransportFactory([
        make_success("other-request", {"ok": True}),
    ])
    client = BridgeClient(
        "ws://127.0.0.1:19001",
        token_env="RVR_BRIDGE_TOKEN",
        bridge_session_id="session-1",
        window_binding="window-1",
        transport_factory=factory,
    )

    with pytest.raises(JsonRpcError) as exc_info:
        await client.call("rvr.state", request_id="client-request-7")

    assert exc_info.value.code == ERROR_INVALID_REQUEST
    assert "id" in exc_info.value.message
    assert factory.transport is not None
    assert factory.transport.closed is True


@pytest.mark.parametrize(
    "response",
    (
        "not-json",
        {"jsonrpc": "2.0", "result": {"ok": True}},
        {
            "jsonrpc": "2.0",
            "id": "req-1",
            "result": {"ok": True},
            "error": {"code": ERROR_INVALID_REQUEST, "message": "Invalid Request"},
        },
        {"jsonrpc": "2.0", "id": "req-1", "error": {"code": "bad", "message": "Invalid Request"}},
    ),
)
@pytest.mark.asyncio
async def test_bridge_client_rejects_malformed_response(
    monkeypatch: pytest.MonkeyPatch,
    response: dict[str, object] | str,
) -> None:
    monkeypatch.setenv("RVR_BRIDGE_TOKEN", "token-1")
    factory = MemoryTransportFactory([response])
    client = BridgeClient(
        "ws://127.0.0.1:19001",
        token_env="RVR_BRIDGE_TOKEN",
        bridge_session_id="session-1",
        window_binding="window-1",
        transport_factory=factory,
    )

    with pytest.raises(JsonRpcError) as exc_info:
        await client.call("rvr.state", request_id="req-1")

    assert exc_info.value.code == ERROR_INVALID_REQUEST
    assert factory.transport is not None
    assert factory.transport.closed is True


@pytest.mark.asyncio
async def test_bridge_client_rejects_stale_session_id(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RVR_BRIDGE_TOKEN", "token-1")
    client = BridgeClient(
        "ws://127.0.0.1:19001",
        token_env="RVR_BRIDGE_TOKEN",
        bridge_session_id="session-1",
        window_binding="window-1",
        transport_factory=MemoryTransportFactory([
            make_error(
                "req-1",
                ERROR_SECURITY_DENIED,
                "Stale bridge session",
                {"bridgeSessionId": "session-2"},
            ),
        ]),
    )

    with pytest.raises(JsonRpcError) as exc_info:
        await client.call("rvr.click", {"target": {"testId": "login.submit"}}, request_id="req-1")

    assert exc_info.value.code == ERROR_SECURITY_DENIED
    assert "session" in exc_info.value.message


@pytest.mark.asyncio
async def test_bridge_client_rejects_stale_session_id_in_success_response(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RVR_BRIDGE_TOKEN", "token-1")
    client = BridgeClient(
        "ws://127.0.0.1:19001",
        token_env="RVR_BRIDGE_TOKEN",
        bridge_session_id="session-1",
        window_binding="window-1",
        transport_factory=MemoryTransportFactory([
            make_success("req-1", {"bridgeSessionId": "session-2", "windowBinding": "window-1"}),
        ]),
    )

    with pytest.raises(JsonRpcError) as exc_info:
        await client.call("rvr.state", request_id="req-1")

    assert exc_info.value.code == ERROR_SECURITY_DENIED
    assert "session" in exc_info.value.message


@pytest.mark.asyncio
async def test_bridge_client_rejects_wrong_window_binding(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RVR_BRIDGE_TOKEN", "token-1")
    client = BridgeClient(
        "ws://127.0.0.1:19001",
        token_env="RVR_BRIDGE_TOKEN",
        bridge_session_id="session-1",
        window_binding="window-1",
        transport_factory=MemoryTransportFactory([
            make_error(
                "req-1",
                ERROR_SECURITY_DENIED,
                "Wrong window binding",
                {"windowBinding": "window-2"},
            ),
        ]),
    )

    with pytest.raises(JsonRpcError) as exc_info:
        await client.call("rvr.click", {"target": {"testId": "login.submit"}}, request_id="req-1")

    assert exc_info.value.code == ERROR_SECURITY_DENIED
    assert "window" in exc_info.value.message


@pytest.mark.asyncio
async def test_bridge_client_rejects_missing_binding_evidence_in_state_response(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("RVR_BRIDGE_TOKEN", "token-1")
    client = BridgeClient(
        "ws://127.0.0.1:19001",
        token_env="RVR_BRIDGE_TOKEN",
        bridge_session_id="session-1",
        window_binding="window-1",
        transport_factory=MemoryTransportFactory([
            make_success("req-1", {"currentPage": "login"}),
        ]),
    )

    with pytest.raises(JsonRpcError) as exc_info:
        await client.call("rvr.state", request_id="req-1")

    assert exc_info.value.code == ERROR_SECURITY_DENIED
    assert "session" in exc_info.value.message


@pytest.mark.asyncio
async def test_bridge_client_accepts_active_window_as_binding_evidence(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RVR_BRIDGE_TOKEN", "token-1")
    client = BridgeClient(
        "ws://127.0.0.1:19001",
        token_env="RVR_BRIDGE_TOKEN",
        bridge_session_id="session-1",
        window_binding="window-1",
        transport_factory=MemoryTransportFactory([
            make_success("req-1", {"bridgeSessionId": "session-1", "activeWindow": "window-1"}),
        ]),
    )

    result = await client.call("rvr.state", request_id="req-1")

    assert result["activeWindow"] == "window-1"


@pytest.mark.asyncio
async def test_bridge_client_rejects_wrong_window_binding_in_success_response(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RVR_BRIDGE_TOKEN", "token-1")
    client = BridgeClient(
        "ws://127.0.0.1:19001",
        token_env="RVR_BRIDGE_TOKEN",
        bridge_session_id="session-1",
        window_binding="window-1",
        transport_factory=MemoryTransportFactory([
            make_success("req-1", {"bridgeSessionId": "session-1", "windowBinding": "window-2"}),
        ]),
    )

    with pytest.raises(JsonRpcError) as exc_info:
        await client.call("rvr.state", request_id="req-1")

    assert exc_info.value.code == ERROR_SECURITY_DENIED
    assert "window" in exc_info.value.message


@pytest.mark.asyncio
async def test_bridge_client_normalizes_transport_recv_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RVR_BRIDGE_TOKEN", "token-1")
    transport = RaisingTransport(recv_error=EOFError("closed"))
    client = BridgeClient(
        "ws://127.0.0.1:19001",
        token_env="RVR_BRIDGE_TOKEN",
        bridge_session_id="session-1",
        window_binding="window-1",
        transport_factory=StaticTransportFactory(transport),
    )

    with pytest.raises(JsonRpcError) as exc_info:
        await client.call("rvr.state", request_id="req-1")

    assert exc_info.value.code == ERROR_INVALID_REQUEST
    assert "transport" in exc_info.value.message
    assert transport.closed is True


@pytest.mark.asyncio
async def test_bridge_client_close_failure_does_not_mask_protocol_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RVR_BRIDGE_TOKEN", "token-1")
    transport = RaisingTransport(close_error=RuntimeError("close failed"))
    transport.responses = ["not-json"]
    client = BridgeClient(
        "ws://127.0.0.1:19001",
        token_env="RVR_BRIDGE_TOKEN",
        bridge_session_id="session-1",
        window_binding="window-1",
        transport_factory=StaticTransportFactory(transport),
    )

    with pytest.raises(JsonRpcError) as exc_info:
        await client.call("rvr.state", request_id="req-1")

    assert exc_info.value.code == ERROR_INVALID_REQUEST
    assert "valid JSON" in exc_info.value.message
    assert transport.closed is True


@pytest.mark.asyncio
async def test_bridge_client_websocket_factory_disables_proxy(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[dict[str, object]] = []
    transport = MemoryTransport([])

    async def connect(
        uri: str,
        *,
        additional_headers: dict[str, str] | None = None,
        proxy: str | None = "",
    ) -> MemoryTransport:
        calls.append({"uri": uri, "additional_headers": additional_headers, "proxy": proxy})
        return transport

    fake_websockets = types.SimpleNamespace(connect=connect)
    monkeypatch.setitem(sys.modules, "websockets", fake_websockets)

    result = await _websocket_transport_factory("ws://127.0.0.1:19001", {"Authorization": "Bearer token-1"})

    assert result is transport
    assert calls == [
        {
            "uri": "ws://127.0.0.1:19001",
            "additional_headers": {"Authorization": "Bearer token-1"},
            "proxy": None,
        }
    ]
