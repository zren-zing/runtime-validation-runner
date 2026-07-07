from __future__ import annotations

import json

import pytest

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
