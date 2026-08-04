# Bridge Contract

Status: Draft
Date: 2026-07-06

## Purpose

This document defines the minimal Qt Testability Bridge contract for
`runtime-validation-runner-v3`.

The bridge is a C++/Qt test-build automation surface exposed over local
WebSocket + JSON-RPC. It gives the runner a stable way to observe QML/QObject
state and execute allowlisted UI actions. It is not a business API and not a
release-build feature.

## Required Commands

The initial bridge supports these commands:

```text
state
tree
find
property
click
rightClick
doubleClick
drag
type
focus
select
toggle
keyChord
wait
screenshot
logs
```

## Transport

Bridge transport uses local WebSocket + JSON-RPC.

Requirements:

- Bind only to localhost.
- Require a per-run token during connection setup.
- Use JSON-RPC request ids so runner traces can correlate commands and
  responses.
- Support long-running waits without blocking unrelated requests.
- Support bridge-originated event messages later for logs or state changes.

The protocol uses JSON-RPC 2.0.
Command methods use the `rvr.` namespace.

Request:

```json
{
  "jsonrpc": "2.0",
  "id": "req-001",
  "method": "rvr.state",
  "params": {
    "bridgeSessionId": "<session-id>",
    "windowBinding": "<window-id>"
  }
}
```

Success response:

```json
{
  "jsonrpc": "2.0",
  "id": "req-001",
  "result": {
    "bridgeSessionId": "<session-id>",
    "windowBinding": "<window-id>",
    "currentPage": "page.login"
  }
}
```

Error response:

```json
{
  "jsonrpc": "2.0",
  "id": "req-001",
  "error": {
    "code": -32010,
    "message": "Target not found",
    "data": {
      "bridgeSessionId": "<session-id>",
      "windowBinding": "<window-id>",
      "target": {"testId": "login.submit"},
      "page": "page.login"
    }
  }
}
```

Reserved v3 error code ranges:

| Range | Meaning |
| --- | --- |
| `-32010` to `-32019` | Target resolution errors |
| `-32020` to `-32029` | Precondition failures |
| `-32030` to `-32039` | Action failures |
| `-32040` to `-32049` | Wait and timeout failures |
| `-32050` to `-32059` | Security and authorization failures |
| `-32060` to `-32069` | Evidence and redaction failures |

Bridge-originated event messages use JSON-RPC notifications without `id`:

```json
{
  "jsonrpc": "2.0",
  "method": "event.log",
  "params": {
    "level": "info",
    "message": "Page changed",
    "page": "page.home"
  }
}
```

## State

`state` returns the current high-level application state.

Required fields:

```json
{
  "appId": "<app-id>",
  "bridgeSessionId": "<session-id>",
  "windowBinding": "<window-id>",
  "currentPage": "page.login",
  "route": "/login",
  "loading": false
}
```

`currentPage` should be stable and should not depend on translated UI text.
`activeWindow` may be returned as a compatibility alias for `windowBinding`.

## Fixture Model

Fixture-only state transitions are specified in
[`fixture-contract.md`](fixture-contract.md). They are deterministic CI model
data and do not add commands, properties, mutations, or authority to the live
Qt bridge.

## Tree

`tree` returns a reduced semantic object tree. It should not dump unrestricted
raw business data.

Example:

```json
{
  "page": "page.login",
  "elements": [
    {
      "testId": "login.username",
      "objectName": "login.username",
      "role": "input",
      "label": "Username",
      "enabled": true,
      "visible": true,
      "bounds": {"x": 100, "y": 120, "width": 300, "height": 32}
    },
    {
      "testId": "login.submit",
      "objectName": "login.submit",
      "role": "button",
      "label": "Sign in",
      "enabled": true,
      "visible": true,
      "bounds": {"x": 100, "y": 180, "width": 120, "height": 32}
    }
  ]
}
```

## Find

`find` resolves a target by stable semantic locator.

Supported locator fields:

- `testId`
- `objectName`
- `role`
- `page`
- optional parent scope

The bridge must fail when a locator matches zero or multiple visible candidates
unless the request explicitly asks for a list operation.

## Property

`property` reads safe properties only.

Allowed default properties:

- `visible`
- `enabled`
- `text`
- `value`
- `checked`
- `currentIndex`
- `rowCount`
- `bounds`
- `focused`

Password, token, account, and secure-edit values must not be returned.

## Actions

Actions are allowlisted and must validate preconditions.

Minimum action set:

- `click`
- `rightClick`
- `doubleClick`
- `drag`
- `type`
- `select`
- `toggle`
- `focus`
- `keyChord` (targetless live direct action)

Every target-bound action must prove:

- target exists uniquely
- target is on the expected page
- target is visible
- target is enabled
- target is inside the bound window
- requested action is allowlisted for the target role

MVP actions are limited to low-risk and recoverable workflows. Destructive or
unrecoverable actions must fail validation unless a later decision explicitly
adds an approval and rollback model.

Ordinary username/password login is allowed in the MVP. Password values must
enter the bridge only as write-only action input from a `secretRef`; the bridge
must not return password text, include it in logs, or persist it in evidence.
MFA, CAPTCHA, and external identity challenge automation are out of scope. Live
client validation must not solve or bypass those challenges. Test environments
should disable them or provide deterministic non-production fixtures; otherwise
the run must stop as blocked with evidence.

Action dispatch should prefer the least intrusive mechanism that still triggers
the same application behavior a user would trigger:

1. semantic allowlisted control action when the target exposes a reliable public
   action and it drives the same bindings/signals as user input
2. in-process Qt event dispatch to the bound `QQuickWindow` when semantic action
   is insufficient for QML bindings, validators, `MouseArea`, or custom controls
3. no OS-level physical mouse/keyboard injection

The bridge must not move the desktop cursor, type into the active OS window, or
use desktop-wide input APIs. In-process Qt event dispatch is still a real
application interaction and should be recorded in evidence as the dispatch mode.

For `click`, an implementation may synthesize a `QMouseEvent` press/release at
the target's center in the bound `QQuickWindow` after target preconditions pass.
For `rightClick`, an implementation may synthesize a right-button
press/release at the target center in the same bound window. For `doubleClick`,
an implementation may synthesize the Qt window event sequence needed for QML
`MouseArea` double-click handlers in the same bound window.
For `drag`, an implementation may synthesize press/move/release events from the
target center to a caller-provided delta in the same bound window. For `type`, an
implementation may focus the target and synthesize `QKeyEvent` input into the
bound window when direct value assignment would skip validators or QML change
signals.

`keyChord` accepts a canonical `key` string and a unique `modifiers` array
containing only `Ctrl`, `Alt`, `Shift`, or `Meta`. It does not resolve an action
target. The bridge must validate the canonical key against the consuming
application's physical-keyboard vocabulary, reject malformed input or a missing
bound `QQuickWindow`, send press/release only to that bound window, and return
`dispatchMode: qt-bound-window-key-event` with the normal session/window binding
evidence. It must never fall back to desktop-wide keyboard injection.

When authoring locators for actions, include `testId`, `role`, and `page`
whenever possible. If duplicate visible targets share a `testId`, callers must
add `role` or another stable scope. The bridge should fail ambiguous actions
instead of guessing.

## Wait

`wait` polls a page, object, property, or signal condition until ready or
timeout.

Example:

```json
{
  "target": {"testId": "home.title"},
  "property": "visible",
  "equals": true,
  "timeoutMs": 5000
}
```

Target resolution remains part of the wait contract. A wait must fail immediately
with `ERROR_TARGET_AMBIGUOUS` (`-32011`) when the locator matches multiple
unrelated visible targets; implementations must not convert ambiguity into a wait
timeout. A missing target may remain unsatisfied until the deadline because live
QML controls can be created while polling. Static fixture implementations may
return `ERROR_TARGET_NOT_FOUND` (`-32010`) immediately when no transition can
materialize the target. `ERROR_WAIT_CONDITION_FAILED` (`-32040`) is reserved for
a condition that remains unsatisfied through the deadline.

## Logs

`logs` returns a bounded, redacted application log tail for the bound bridge
session and window. It is optional when projects prefer runtime-configured file
or glob sources, but bridge implementations that expose application logs must
use this command rather than unrestricted filesystem discovery.

Request params:

```json
{
  "tailLines": 200
}
```

Success response:

```json
{
  "bridgeSessionId": "<session-id>",
  "windowBinding": "<window-id>",
  "entries": [
    {"level": "info", "message": "Login submitted"}
  ]
}
```

The bridge must not return secret values in log messages. The runner still
applies its own redaction before writing sanitized evidence.

## Evidence

Default evidence is a redacted summary. Failure evidence may include restricted
local artifacts.

Failure evidence should include:

- command
- target
- current page
- matched candidates
- preconditions
- postconditions
- screenshot path
- reduced tree path
- redacted log path
- relevant redacted API request/response outcome when available
- live feedback artifact path for each mutating action when live proof is used

Raw evidence is restricted by default. Screenshots, tree dumps, property dumps,
and logs must not be uploaded or committed unless a sanitized derivative is
created.

## Security Requirements

- Disable the bridge in release builds.
- Enable the bridge only through explicit test configuration.
- Use local WebSocket + JSON-RPC.
- Bind only to localhost.
- Require a per-run token.
- Reject stale sessions.
- Reject cross-window operations.
- Keep action and property allowlists explicit.
- Do not expose arbitrary QML method calls.
- Do not expose unrestricted property mutation.

## QML Conventions

QML files should expose only stable automation identity and minimal page state:

- `objectName` or `testId` for pages and actionable controls.
- Stable roles where custom components do not map cleanly to common controls.
- Read-only page state needed to prove current route or mode.

QML files should not contain test-only business shortcuts or custom automation
logic. The bridge module owns traversal, command handling, action gating, and
evidence capture.
