# Fixture Contract

Status: Draft
Date: 2026-07-16

## Purpose

Fixture transitions model deterministic UI state changes for authoring and CI.
They are private to `FixtureBridge`; they never extend the live Qt bridge,
scenario YAML, locator YAML, exported traces, or SubAgent contracts.

## Transition Shape

An action target may define `onClick`, `onDelete`, `onDoubleClick`, `onDrag`,
`onFocus`, `onRightClick`, `onSelect`, `onToggle`, or `onType`.

```json
{
  "state": {"currentPage": "page.work"},
  "properties": {"focused": false},
  "effects": [
    {
      "target": {
        "testId": "records.item.owned",
        "role": "row",
        "page": "page.work"
      },
      "set": {"visible": false}
    }
  ]
}
```

`state` updates high-level fixture state. `properties` updates the action
target and remains supported for compatibility. `remove` and `removed` remain
supported only for `onDelete` compatibility.

## Effects

Every effect target must include non-empty `testId` and `page`; `role` and
`objectName` are optional additional scope. It must resolve to exactly one
fixture target without relying on current visibility or current page.

`set` must be non-empty and may update only `visible`, `enabled`, `focused`,
`checked`, `currentIndex`, and `rowCount`. Effects cannot set text, values,
bounds, methods, nested objects, or arbitrary fields.

For boolean properties, an effect may use the fixture-private value
`"$toggle"` to invert the target's current value on each action. The target
property must already be a boolean; otherwise fixture construction fails before
any action can run. This supports repeatable start/stop controls without
changing the live bridge contract.

All transition effects are resolved and validated before the fixture state is
committed. A malformed, missing, or ambiguous effect fails the action without
changing state, tree, or the recorded action list.

## Assertions And Cleanup

Fixture postconditions read the current `FixtureBridge` state. A known target
may be checked after it becomes hidden or after its page is no longer current;
an off-current-page target evaluates as `visible: false`.

Fixture `delete_if_exists` uses the target's `onDelete` transition. If that
transition has no target property update, cleanup hides the matched target.
Live cleanup remains unsupported and is not affected by this contract.
