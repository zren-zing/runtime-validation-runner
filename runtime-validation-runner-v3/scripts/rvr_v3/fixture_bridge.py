from __future__ import annotations

from copy import deepcopy
from typing import Any

from rvr_v3.jsonrpc import (
    ERROR_INVALID_REQUEST,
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
TRANSITION_SETTABLE_PROPERTIES = {
    "checked",
    "currentIndex",
    "enabled",
    "focused",
    "rowCount",
    "visible",
}
_EFFECT_LOCATOR_FIELDS = {"testId", "objectName", "page", "role"}
_TOGGLE_MARKER = "$toggle"
_TRANSITION_KEYS = {"effects", "properties", "remove", "removed", "state"}
_TRANSITION_EVENTS = {"onClick", "onDelete", "onDoubleClick", "onDrag", "onFocus", "onRightClick", "onSelect", "onToggle", "onType"}

_ACTION_ROLES: dict[str, set[str]] = {
    "click": {"button", "checkbox", "link", "menuitem", "option", "panel", "radio", "tab"},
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
        validate_fixture_transitions(self._targets)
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
        return self._read_property(target, name)

    def property_for_assertion(self, locator: dict[str, Any], name: str) -> Any:
        target = self._resolve_fixture_target(locator)
        if name == "visible" and not self._is_current_page_target(target):
            return False
        return self._read_property(target, name)

    def delete_if_exists(self, locator: dict[str, Any], match: dict[str, Any]) -> str:
        try:
            target = self._target_ref(locator)
        except JsonRpcError as error:
            if error.code == ERROR_TARGET_NOT_FOUND:
                return "not_found"
            raise
        if not _target_matches_cleanup_match(target, match):
            return "mismatched"
        self._commit_transition(target, "onDelete", implicit_remove=True)
        return "deleted"

    def _read_property(self, target: dict[str, Any], name: str) -> Any:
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
        self._commit_transition(
            target,
            "onClick",
            action_record={"action": "click", "target": str(target.get("testId", ""))},
        )
        return self.state()

    def right_click(self, locator: dict[str, Any]) -> dict[str, Any]:
        target = self._target_for_action(locator, "rightClick")
        self._commit_transition(
            target,
            "onRightClick",
            action_record={"action": "rightClick", "target": str(target.get("testId", ""))},
        )
        return self.state()

    def double_click(self, locator: dict[str, Any]) -> dict[str, Any]:
        target = self._target_for_action(locator, "doubleClick")
        self._commit_transition(
            target,
            "onDoubleClick",
            action_record={"action": "doubleClick", "target": str(target.get("testId", ""))},
        )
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
        self._commit_transition(target, "onType", action_record=entry, target_updates={"value": value})
        return self.state()

    def focus(self, locator: dict[str, Any]) -> dict[str, Any]:
        target = self._target_for_action(locator, "focus")
        self._commit_transition(
            target,
            "onFocus",
            action_record={"action": "focus", "target": str(target.get("testId", ""))},
        )
        return self.state()

    def drag(
        self,
        locator: dict[str, Any],
        *,
        delta_x: int | float,
        delta_y: int | float = 0,
    ) -> dict[str, Any]:
        target = self._target_for_action(locator, "drag")
        self._commit_transition(
            target,
            "onDrag",
            action_record={
                "action": "drag",
                "target": str(target.get("testId", "")),
                "deltaX": delta_x,
                "deltaY": delta_y,
            },
        )
        return self.state()

    def select(self, locator: dict[str, Any], value: str) -> dict[str, Any]:
        target = self._target_for_action(locator, "select")
        self._commit_transition(
            target,
            "onSelect",
            action_record={"action": "select", "target": str(target.get("testId", "")), "value": value},
            target_updates={"value": value},
        )
        return self.state()

    def toggle(self, locator: dict[str, Any]) -> dict[str, Any]:
        target = self._target_for_action(locator, "toggle")
        self._commit_transition(
            target,
            "onToggle",
            action_record={"action": "toggle", "target": str(target.get("testId", ""))},
        )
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
        actual = self.property_for_assertion(target_locator, property_name)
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

    def _resolve_fixture_target(self, locator: dict[str, Any]) -> dict[str, Any]:
        matches = [target for target in self._targets if _matches_fixture_locator(target, locator)]
        if not matches:
            raise JsonRpcError(ERROR_TARGET_NOT_FOUND, "Fixture effect target not found", {"locator": locator.copy()})
        if len(matches) > 1:
            raise JsonRpcError(
                ERROR_TARGET_AMBIGUOUS,
                "Fixture effect target is ambiguous",
                {"matches": [str(match.get("testId", "")) for match in matches]},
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

    def _is_current_page_target(self, target: dict[str, Any]) -> bool:
        current_page = self._current_page()
        return not current_page or target.get("page") == current_page

    def _record(self, action: dict[str, Any]) -> None:
        self.actions = [*self.actions, deepcopy(action)]

    def _commit_transition(
        self,
        target: dict[str, Any],
        key: str,
        *,
        action_record: dict[str, Any] | None = None,
        target_updates: dict[str, Any] | None = None,
        implicit_remove: bool = False,
    ) -> None:
        next_state = deepcopy(self._state)
        next_targets = deepcopy(self._targets)
        target_index = self._targets.index(target)
        next_target = next_targets[target_index]
        if target_updates:
            next_target.update(deepcopy(target_updates))

        transition = _mapping(next_target.get(key))
        next_state.update(deepcopy(_mapping(transition.get("state"))))
        legacy_properties = _mapping(transition.get("properties"))
        _validate_transition_set(legacy_properties)
        if legacy_properties:
            next_target.update(deepcopy(legacy_properties))
        elif implicit_remove or transition.get("remove") is True or transition.get("removed") is True:
            next_target["visible"] = False

        for effect in _sequence(transition.get("effects")):
            effect_target, properties = _validate_effect(effect, next_targets)
            _apply_effect_properties(effect_target, properties)

        self._state = next_state
        self._targets = next_targets
        if action_record is not None:
            self._record(action_record)


def _mapping(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _sequence(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _validate_effect_locator(locator: dict[str, Any]) -> None:
    if set(locator) - _EFFECT_LOCATOR_FIELDS:
        raise JsonRpcError(ERROR_INVALID_REQUEST, "Fixture effect locator contains unsupported fields")
    if not isinstance(locator.get("testId"), str) or not locator["testId"]:
        raise JsonRpcError(ERROR_INVALID_REQUEST, "Fixture effect locator requires testId")
    if not isinstance(locator.get("page"), str) or not locator["page"]:
        raise JsonRpcError(ERROR_INVALID_REQUEST, "Fixture effect locator requires page")
    if "role" in locator and not isinstance(locator["role"], str):
        raise JsonRpcError(ERROR_INVALID_REQUEST, "Fixture effect locator role must be a string")
    if "objectName" in locator and not isinstance(locator["objectName"], str):
        raise JsonRpcError(ERROR_INVALID_REQUEST, "Fixture effect locator objectName must be a string")


def _validate_transition_set(properties: dict[str, Any]) -> None:
    unsupported = set(properties) - TRANSITION_SETTABLE_PROPERTIES
    if unsupported:
        fields = ", ".join(sorted(unsupported))
        raise JsonRpcError(ERROR_INVALID_REQUEST, f"Fixture transition sets unsupported fields: {fields}")


def _validate_effect(effect: Any, targets: list[dict[str, Any]]) -> tuple[dict[str, Any], dict[str, Any]]:
    if not isinstance(effect, dict) or set(effect) != {"target", "set"}:
        raise JsonRpcError(ERROR_INVALID_REQUEST, "Fixture effect requires target and set only")
    locator = effect.get("target")
    properties = effect.get("set")
    if not isinstance(locator, dict) or not isinstance(properties, dict) or not properties:
        raise JsonRpcError(ERROR_INVALID_REQUEST, "Fixture effect target and set must be non-empty mappings")
    _validate_effect_locator(locator)
    _validate_transition_set(properties)
    matches = [target for target in targets if _matches_fixture_locator(target, locator)]
    if not matches:
        raise JsonRpcError(ERROR_TARGET_NOT_FOUND, "Fixture effect target not found", {"locator": locator.copy()})
    if len(matches) > 1:
        raise JsonRpcError(
            ERROR_TARGET_AMBIGUOUS,
            "Fixture effect target is ambiguous",
            {"matches": [str(match.get("testId", "")) for match in matches]},
        )
    _validate_toggle_effect_properties(matches[0], properties)
    return matches[0], properties


def _validate_toggle_effect_properties(target: dict[str, Any], properties: dict[str, Any]) -> None:
    for name, value in properties.items():
        if value == _TOGGLE_MARKER and not isinstance(target.get(name), bool):
            raise JsonRpcError(
                ERROR_INVALID_REQUEST,
                f"Fixture effect toggle requires boolean target property: {name}",
            )


def _apply_effect_properties(target: dict[str, Any], properties: dict[str, Any]) -> None:
    for name, value in properties.items():
        target[name] = not target[name] if value == _TOGGLE_MARKER else deepcopy(value)


def _matches_fixture_locator(target: dict[str, Any], locator: dict[str, Any]) -> bool:
    return all(target.get(key) == value for key, value in locator.items())


def _target_matches_cleanup_match(target: dict[str, Any], match: dict[str, Any]) -> bool:
    return all(target.get(key) == value for key, value in match.items())


def validate_fixture_transitions(targets: list[dict[str, Any]]) -> None:
    for target in targets:
        for event in _TRANSITION_EVENTS:
            if event not in target:
                continue
            transition = target[event]
            if not isinstance(transition, dict):
                raise JsonRpcError(ERROR_INVALID_REQUEST, f"Fixture transition {event} must be a mapping")
            unknown = set(transition) - _TRANSITION_KEYS
            if unknown:
                fields = ", ".join(sorted(unknown))
                raise JsonRpcError(ERROR_INVALID_REQUEST, f"Fixture transition {event} contains unsupported fields: {fields}")
            if "state" in transition and not isinstance(transition["state"], dict):
                raise JsonRpcError(ERROR_INVALID_REQUEST, f"Fixture transition {event} state must be a mapping")
            if "properties" in transition:
                properties = transition["properties"]
                if not isinstance(properties, dict):
                    raise JsonRpcError(ERROR_INVALID_REQUEST, f"Fixture transition {event} properties must be a mapping")
                _validate_transition_set(properties)
            if "effects" in transition:
                effects = transition["effects"]
                if not isinstance(effects, list) or not effects:
                    raise JsonRpcError(ERROR_INVALID_REQUEST, f"Fixture transition {event} effects must be a non-empty list")
                for effect in effects:
                    _validate_effect(effect, targets)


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
