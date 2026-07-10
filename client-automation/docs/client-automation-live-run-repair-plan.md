# Client Automation Live Execution And Map Repair Plan

Status: Accepted implementation scope
Date: 2026-07-02

## Purpose

This plan closes the loop between `client-automation-testing` and
`client-automation-mapper` for application-neutral desktop client automation.
Testing owns execution truth. Mapper owns map repair and coverage diagnosis.

The design remains UIA-first with proof-only vision fallback. It does not add
source scanning, hidden application protocols, bridge drivers, or any automation
lane beyond UIA and vision.

This document is not a version plan. The two skills are expected to implement
the full target behavior described here.

## Goals

- Execute compiled scenarios against a bound local target window.
- Emit structured live result JSON with functional status, automation health,
  coverage gaps, feedback events, redaction metadata, and physical-input
  requirement metadata.
- Produce `map-feedback.json` when live execution finds missing locators,
  ambiguous paths, missing dynamic states, unsupported UIA actions, or
  unobservable assertions.
- Let mapper consume feedback and write reviewable map patches without
  silently changing reviewed maps.
- Support targeted state capture for dynamic UI such as context menus, dialogs,
  dropdowns, and newly visible panels.
- Make path inference explicit and auditable instead of silently treating a
  weak locator match as business truth.
- Report missing UIA exposure when a business chain cannot be fully
  self-verified through the available automation surface.

## Non-Goals

- No bridge or hidden backdoor execution path.
- No source scanning.
- No vision-driven clicking, typing, dragging, or mutation.
- No automatic approval of generated locators, flows, or assertions.
- No application-specific map content in reusable skill documentation.
- No real mouse or keyboard operation in the current implementation.

## Selected Commands

Testing live execution:

```powershell
python client-automation/client-automation-testing/scripts/client_automation_testing.py run `
  --automation-root <root> `
  --scenario <scenario-yaml> `
  --environment local `
  --live `
  --window-binding-id <binding-id> `
  --feedback-output <map-feedback.json>
```

Mapper feedback repair:

```powershell
python client-automation/client-automation-mapper/scripts/client_automation_mapper.py apply-feedback `
  --automation-root <root> `
  --feedback <map-feedback.json> `
  --output <map-patch.json>
```

Mapper targeted state capture:

```powershell
python client-automation/client-automation-mapper/scripts/client_automation_mapper.py capture-state `
  --automation-root <root> `
  --fixture <state-fixture.json> `
  --reason <reason> `
  --output <state-capture.json>
```

## Testing Responsibilities

Testing must:

- validate and compile authored scenarios before live execution
- use UIA as the only interactive lane
- keep vision as proof-only for screenshots, visual waits, and visual
  assertions
- execute `click`, `fill`, `invoke`, `type`, `wait`, `wait_visible`, `assert`,
  `read`, `screenshot`, `right_click`, `double_click`, and `drag` only when the
  compiled contract allows the selected lane
- emit `failed-coverage` when the business flow cannot be automated reliably
- write `map-feedback.json` when mapper can repair or diagnose the gap
- record path candidates and stop when the next mutating action is ambiguous
- separate functional failure from automation coverage failure

Testing must not treat "the click happened" as business success. A scenario
needs a declared postcondition or an explicit assertion gap must be reported.

## Mapper Responsibilities

Mapper must:

- consume `map-feedback.json`
- produce generated, reviewable `map-patch.json`
- preserve reviewed and `ci-approved` locators and flows
- capture dynamic UI state in a targeted way instead of regenerating the whole
  map by default
- report when UIA exposure is missing and the map cannot self-verify the
  business chain
- provide candidate locators, candidate flow patches, vision proof candidates,
  or "cannot repair from current evidence"

Generated map patches are not reviewed. A human or explicit review command must
promote them before they can be used as reviewed CI truth.

## Collaboration Contract

Testing and mapper share:

- YAML contracts
- compiled execution IR
- window binding identity
- coverage gap vocabulary
- feedback artifacts
- map patch artifacts
- evidence and redaction metadata

Testing emits feedback. Mapper converts feedback into repair artifacts. Testing
reruns the scenario after reviewed map changes.

## Path Inference Policy

When a business step can map to more than one UI path, testing must rank paths
instead of choosing the first similar locator.

Priority order:

1. authored paths in `flows.yaml`
2. reviewed flows and reviewed locators
3. mapper-confirmed dynamic action paths
4. generated candidates from current map and runtime evidence
5. weak name-similar candidates

If the top candidate is weak or multiple candidates are plausible, testing must
either try candidates in priority order only when each attempt is reversible and
non-destructive, or stop with a coverage gap when the next action mutates state.

The result should record candidate paths considered, selected path, selection
reason, rejected alternatives, and whether user feedback changed the path.

## Physical Input Policy

The current implementation does not operate the user's real mouse or keyboard.

Priority order for future-capable action resolution remains:

1. UIA patterns such as invoke, value, selection, expand-collapse, and toggle
2. UIA control-level click or set-value
3. target-window-scoped coordinate action after explicit policy approval
4. real mouse or keyboard action after explicit policy approval

For the current implementation, declared `right_click`, `double_click`, and
`drag` steps are first-class actions, but physical-input reporting is metadata
only. The result records that physical input is required while keeping
`used: false`.

Required metadata shape:

```json
{
  "physicalInput": {
    "used": false,
    "required": true,
    "reason": "uia-action-unsupported",
    "action": "right_click",
    "target": "device.node",
    "windowBindingId": "<binding-id>",
    "idleState": "idle",
    "userApprovalRequired": true,
    "userApprovalObtained": false
  }
}
```

If no physical-input-capable action is required, the result uses:

```json
{
  "physicalInput": {
    "used": false
  }
}
```

## Feedback Contract

`map-feedback.json` is the testing-to-mapper handoff artifact.

```json
{
  "apiVersion": "client-automation-feedback.v1",
  "scenarioId": "scenario-id",
  "runId": "run-id",
  "windowBindingId": "binding-id",
  "sourceHashes": {
    "locators.yaml": "sha256:<hash>",
    "flows.yaml": "sha256:<hash>",
    "scenarios/example.yaml": "sha256:<hash>"
  },
  "events": [
    {
      "eventId": "event-001",
      "severity": "blocking",
      "scenarioId": "scenario-id",
      "scenarioStepId": "open-context-menu",
      "action": "right_click",
      "target": "item.node",
      "status": "dynamic-state-missing",
      "reason": "context menu opened but no reviewed menu item locator exists",
      "requestedMapperAction": "capture-context-menu",
      "candidateHints": [],
      "evidence": []
    }
  ]
}
```

Valid feedback statuses:

- `locator-missing`
- `locator-ambiguous`
- `dynamic-state-missing`
- `wrong-path-candidate`
- `uia-action-unsupported`
- `uia-assertion-unobservable`
- `vision-proof-required`
- `physical-input-required`
- `user-confirmation-required`

## Map Patch Contract

Mapper writes reviewable patches, not automatic map rewrites.

```json
{
  "apiVersion": "client-automation-map-patch.v1",
  "feedbackRunId": "run-id",
  "scenarioId": "scenario-id",
  "changes": [
    {
      "changeId": "change-001",
      "type": "capture-required",
      "reviewState": "generated",
      "sourceEventId": "event-001",
      "target": "item.node",
      "action": "right_click",
      "reason": "context menu item missing",
      "requestedMapperAction": "capture-context-menu"
    }
  ]
}
```

## Coverage Gap Reporting

Every unresolved automation gap must report:

- scenario ID
- flow name when available
- step ID
- target
- action
- driver
- fallback driver when available
- gap class
- whether the business scenario completed
- whether automation health is blocked, degraded, or known-fallback
- remediation recommendation

Approved remediations:

- improve UIA exposure
- add a reviewed UIA locator
- add reviewed vision proof for visual waits or assertions
- adjust the authored flow after confirmation
- mark the scenario blocked with owner and reason

Interactive action gaps cannot be remediated by vision.

## UIA Exposure Loss Handling

When a client screen or business operation lacks enough UIA exposure for full
chain self-verification, mapper must report the missing point instead of letting
coverage disappear.

The report should identify:

- scenario and step
- target and action
- missing selector, missing control pattern, missing dynamic state, or missing
  assertion surface
- whether vision can provide proof-only evidence
- recommended UIA exposure change or map repair action

Testing must surface that report as a coverage gap. It must not convert missing
UIA exposure into a passing test only because a visual screenshot looks correct.

## Acceptance Shape

An accepted end-to-end scenario must include this application-neutral shape:

1. start from an authenticated main window
2. open a collection or grouping panel
3. create a named group
4. open an item tree or list
5. open a context menu or equivalent dynamic state on an item
6. choose the action that associates the item with the group
7. select the target group in any resulting dialog, menu, or dropdown
8. confirm the action
9. verify that the group contains the item, or verify an observable count or
   state change
10. report a UIA assertion gap when the postcondition cannot be observed by UIA
    and only proof-only vision is available

The scenario is accepted only when testing can execute through reviewed map
content or produce structured feedback that mapper can turn into reviewable
repair artifacts.
