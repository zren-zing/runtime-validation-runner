from __future__ import annotations

from copy import deepcopy
from typing import Any

from rvr_v3.jsonrpc import (
    ERROR_PRECONDITION_FAILED,
    ERROR_SECURITY_DENIED,
    ERROR_TARGET_AMBIGUOUS,
    ERROR_TARGET_NOT_FOUND,
    ERROR_UNSUPPORTED_ACTION,
    ERROR_WAIT_CONDITION_FAILED,
    JsonRpcError,
)


REDACTED_SECRET_MARKER = "[REDACTED_SECRET]"
SAFE_PROPERTIES = {
    "bounds",
    "checked",
    "currentIndex",
    "enabled",
    "focused",
    "rowCount",
    "text",
    "value",
    "visible",
}
SENSITIVE_ROLES = {"account", "password", "secure-edit", "secureEdit", "token"}

_ACTION_ROLES: dict[str, set[str]] = {
    "click": {"button", "checkbox", "link", "menuitem", "option", "radio", "tab"},
    "doubleClick": {"button", "checkbox", "link", "menuitem", "option", "radio", "row", "tab", "treeitem"},
    "drag": {"slider"},
    "focus": {"combobox", "input", "password", "qquicktextinput", "searchbox", "textbox"},
    "rightClick": {"button", "checkbox", "link", "menuitem", "option", "radio", "row", "tab", "treeitem"},
    "select": {"combobox", "listbox", "select"},
    "toggle": {"checkbox", "switch"},
    "type": {"combobox", "input", "password", "qquicktextinput", "searchbox", "textbox"},
}


class FixtureBridge:
    def __init__(self, fixture: dict[str, Any]):
        self._fixture = deepcopy(fixture)
        self._state: dict[str, Any] = _mapping(self._fixture.get("state")).copy()
        self._targets: list[dict[str, Any]] = [
            deepcopy(target)
            for target in _sequence(self._fixture.get("targets"))
            if isinstance(target, dict)
        ]
        self.actions: list[dict[str, Any]] = []

    def state(self) -> dict[str, Any]:
        return deepcopy(self._state)

    def tree(self) -> dict[str, Any]:
        return {
            "page": self._current_page(),
            "elements": deepcopy(self._targets),
        }

    def find(self, locator: dict[str, Any]) -> dict[str, Any]:
        matches = [
            target
            for target in self._targets
            if target.get("visible", True) is True and self._matches_locator(target, locator)
        ]
        if not matches:
            target_name = locator.get("testId") or locator.get("name") or locator
            raise JsonRpcError(
                ERROR_TARGET_NOT_FOUND,
                f"Target not found: {target_name}",
                {"locator": locator.copy()},
            )
        if len(matches) > 1:
            match_ids = [str(match.get("testId", "")) for match in matches]
            raise JsonRpcError(
                ERROR_TARGET_AMBIGUOUS,
                "Target is ambiguous",
                {"matches": match_ids},
            )
        return deepcopy(matches[0])

    def property(self, locator: dict[str, Any], name: str) -> Any:
        target = self.find(locator)
        if name not in SAFE_PROPERTIES:
            raise JsonRpcError(
                ERROR_UNSUPPORTED_ACTION,
                f"property {name} is not allowlisted",
                {"property": name, "target": target.get("testId")},
            )
        if name in {"text", "value"} and _is_sensitive_target(target):
            raise JsonRpcError(
                ERROR_SECURITY_DENIED,
                f"Property {name} is not available for sensitive target",
                {"property": name, "target": target.get("testId")},
            )
        return deepcopy(target.get(name))

    def click(self, locator: dict[str, Any]) -> dict[str, Any]:
        target = self._target_for_action(locator, "click")
        self._record({"action": "click", "target": str(target.get("testId", ""))})
        self._apply_transition(target, "onClick")
        return self.state()

    def right_click(self, locator: dict[str, Any]) -> dict[str, Any]:
        target = self._target_for_action(locator, "rightClick")
        self._record({"action": "rightClick", "target": str(target.get("testId", ""))})
        self._apply_transition(target, "onRightClick")
        return self.state()

    def double_click(self, locator: dict[str, Any]) -> dict[str, Any]:
        target = self._target_for_action(locator, "doubleClick")
        self._record({"action": "doubleClick", "target": str(target.get("testId", ""))})
        self._apply_transition(target, "onDoubleClick")
        return self.state()

    def type(
        self,
        locator: dict[str, Any],
        value: str,
        secret: bool = False,
        secret_ref: str | None = None,
    ) -> dict[str, Any]:
        target = self._target_for_action(locator, "type")
        is_secret = secret or _is_sensitive_target(target)
        recorded_value = REDACTED_SECRET_MARKER if is_secret else value
        entry: dict[str, Any] = {
            "action": "type",
            "target": str(target.get("testId", "")),
            "value": recorded_value,
            "secret": is_secret,
        }
        if secret_ref is not None:
            entry["secretRef"] = secret_ref
        self._record(entry)
        target["value"] = value
        self._apply_transition(target, "onType")
        return self.state()

    def focus(self, locator: dict[str, Any]) -> dict[str, Any]:
        target = self._target_for_action(locator, "focus")
        self._record({"action": "focus", "target": str(target.get("testId", ""))})
        self._apply_transition(target, "onFocus")
        return self.state()

    def drag(
        self,
        locator: dict[str, Any],
        *,
        delta_x: int | float,
        delta_y: int | float = 0,
    ) -> dict[str, Any]:
        target = self._target_for_action(locator, "drag")
        self._record(
            {
                "action": "drag",
                "target": str(target.get("testId", "")),
                "deltaX": delta_x,
                "deltaY": delta_y,
            }
        )
        self._apply_transition(target, "onDrag")
        return self.state()

    def select(self, locator: dict[str, Any], value: str) -> dict[str, Any]:
        target = self._target_for_action(locator, "select")
        self._record({"action": "select", "target": str(target.get("testId", "")), "value": value})
        target["value"] = value
        self._apply_transition(target, "onSelect")
        return self.state()

    def toggle(self, locator: dict[str, Any]) -> dict[str, Any]:
        target = self._target_for_action(locator, "toggle")
        self._record({"action": "toggle", "target": str(target.get("testId", ""))})
        self._apply_transition(target, "onToggle")
        return self.state()

    def wait(self, condition: dict[str, Any]) -> dict[str, Any]:
        target_value = condition.get("target")
        property_name = condition.get("property")
        if not isinstance(target_value, dict) or not target_value or not isinstance(property_name, str) or "equals" not in condition:
            raise JsonRpcError(
                ERROR_WAIT_CONDITION_FAILED,
                "Malformed wait condition",
                {"condition": condition.copy()},
            )
        target_locator = target_value.copy()
        actual = self.property(target_locator, property_name)
        expected = condition.get("equals")
        if actual != expected:
            raise JsonRpcError(
                ERROR_WAIT_CONDITION_FAILED,
                "Wait condition not satisfied",
                {
                    "actual": actual,
                    "expected": expected,
                    "property": property_name,
                    "target": target_locator.copy(),
                },
            )
        self._record({"action": "wait", "condition": condition.copy()})
        return self.state()

    def _target_for_action(self, locator: dict[str, Any], action: str) -> dict[str, Any]:
        target = self._target_ref(locator)
        self._validate_action_preconditions(target)
        role = str(target.get("role", ""))
        if role not in _ACTION_ROLES[action]:
            raise JsonRpcError(
                ERROR_UNSUPPORTED_ACTION,
                f"Action {action} is not allowed for role {role}",
                {"action": action, "role": role, "target": target.get("testId")},
            )
        return target

    def _target_ref(self, locator: dict[str, Any]) -> dict[str, Any]:
        matches = [
            target
            for target in self._targets
            if target.get("visible", True) is True and self._matches_locator(target, locator)
        ]
        if not matches:
            target_name = locator.get("testId") or locator.get("name") or locator
            raise JsonRpcError(
                ERROR_TARGET_NOT_FOUND,
                f"Target not found: {target_name}",
                {"locator": locator.copy()},
            )
        if len(matches) > 1:
            match_ids = [str(match.get("testId", "")) for match in matches]
            raise JsonRpcError(
                ERROR_TARGET_AMBIGUOUS,
                "Target is ambiguous",
                {"matches": match_ids},
            )
        return matches[0]

    def _validate_action_preconditions(self, target: dict[str, Any]) -> None:
        if target.get("enabled", True) is False:
            raise JsonRpcError(
                ERROR_PRECONDITION_FAILED,
                "Action target is not enabled",
                {"target": target.get("testId")},
            )

        window_bounds = _mapping(self._state.get("activeWindowBounds")) or _mapping(self._state.get("windowBounds"))
        if not window_bounds:
            return

        target_bounds = _mapping(target.get("bounds"))
        if not _valid_bounds(target_bounds):
            raise JsonRpcError(
                ERROR_PRECONDITION_FAILED,
                "Action target bounds are missing or malformed",
                {"target": target.get("testId")},
            )
        if not _valid_bounds(window_bounds):
            raise JsonRpcError(
                ERROR_PRECONDITION_FAILED,
                "Configured bound window bounds are malformed",
                {"target": target.get("testId")},
            )
        if not _bounds_inside(target_bounds, window_bounds):
            raise JsonRpcError(
                ERROR_PRECONDITION_FAILED,
                "Action target is outside the bound window",
                {"target": target.get("testId")},
            )

    def _matches_locator(self, target: dict[str, Any], locator: dict[str, Any]) -> bool:
        current_page = self._current_page()
        if current_page and target.get("page") != current_page:
            return False
        if "page" in locator and locator.get("page") != target.get("page"):
            return False
        for key, value in locator.items():
            if key == "page":
                continue
            if target.get(key) != value:
                return False
        return True

    def _current_page(self) -> str:
        for key in ("currentPage", "page"):
            value = self._state.get(key)
            if isinstance(value, str) and value:
                return value
        value = self._fixture.get("page")
        return value if isinstance(value, str) else ""

    def _record(self, action: dict[str, Any]) -> None:
        self.actions = [*self.actions, deepcopy(action)]

    def _apply_transition(self, target: dict[str, Any], key: str) -> None:
        transition = _mapping(target.get(key))
        next_state = _mapping(transition.get("state"))
        if next_state:
            self._state = {**self._state, **next_state}


def _mapping(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _sequence(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _is_sensitive_target(target: dict[str, Any]) -> bool:
    role = str(target.get("role", ""))
    return target.get("sensitive") is True or role in SENSITIVE_ROLES


def _valid_bounds(bounds: dict[str, Any]) -> bool:
    return all(isinstance(bounds.get(key), (int, float)) for key in ("x", "y", "width", "height"))


def _bounds_inside(bounds: dict[str, Any], outer: dict[str, Any]) -> bool:
    left = bounds["x"]
    top = bounds["y"]
    right = left + bounds["width"]
    bottom = top + bounds["height"]
    outer_left = outer["x"]
    outer_top = outer["y"]
    outer_right = outer_left + outer["width"]
    outer_bottom = outer_top + outer["height"]
    return left >= outer_left and top >= outer_top and right <= outer_right and bottom <= outer_bottom
