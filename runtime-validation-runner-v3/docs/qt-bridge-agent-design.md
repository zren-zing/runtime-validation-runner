# Qt Bridge And Agent Automation Design

Status: Accepted direction
Date: 2026-07-06

## Purpose

This document records the v3 direction for Qt/QML desktop automation when
Windows UI Automation does not expose enough stable UI structure.

The decision is to support an explicit Qt Testability Bridge as the primary v3
driver lane, paired with a skill-led, agent-assisted loop that can translate a
natural-language scenario into observe-plan-act steps. The bridge is not a
hidden backdoor. It is an application-owned, test-build-gated automation
surface with a narrow command set, local WebSocket + JSON-RPC transport,
authentication, evidence rules, and reviewable scenario artifacts.

V3 is standalone. It does not depend on `client-automation-testing`,
`client-automation-mapper`, or `runtime-validation-runner-v2`.

## Decision

Use `bridge` as the primary driver lane:

- `bridge`: explicit Qt Testability Bridge lane for QML/QObject state,
  properties, limited UI actions, screenshots, logs, and semantic page state.

Optional adapters may exist later:

- `uia`: Windows accessibility support for native controls.
- `vision`: target-window visible proof for assertions.

The overall automation stack is:

```text
natural-language scenario
  |
  v
runtime-validation-runner-v3 skill
  |
  +-- optional SubAgents for exploration, review, and diagnosis
  |
  v
v3 runner
  |
  +-- bridge driver for Qt internal semantic state and controlled actions
  +-- optional uia adapter for native Windows controls
  +-- optional vision adapter for target-window visible proof
  |
  v
bound Qt desktop application
```

The MVP targets QML/Qt Quick first. Bridge is recommended for QML/Qt Quick
applications because those interfaces
are often rendered through Qt Scene Graph instead of native Windows child
controls. UIA may see only a top-level window, pane, or unstable custom nodes.
Bridge lets automation query the Qt object tree and semantic state directly.

## Non-Goals

- No release-build remote control surface.
- No hidden application endpoint.
- No arbitrary business method invocation.
- No test-only business bypass such as "login as admin" or "skip payment".
- No MFA, CAPTCHA, or external identity challenge automation in the MVP.
- No source scanning to infer routes, locators, or business paths.
- No full-desktop screenshots.
- No unreviewed physical-input fallback.
- No destructive or unrecoverable business workflows in the MVP.
- No unrestricted property mutation or QML method invocation.
- No dependency on the existing `client-automation-*` directories.

## Bridge Boundary

Bridge must expose only the minimum surface needed for automation:

- current page, route, active window, and loading state
- QML/QObject tree summaries
- stable `testId` or `objectName` lookup
- selected safe properties such as `visible`, `enabled`, `text`, `value`,
  `checked`, `currentIndex`, `rowCount`, and geometry
- limited actions such as `click`, `type`, `select`, `toggle`, and `focus`
  when the target is visible and enabled
- wait for page, object, property, or signal state
- target-window screenshot
- redacted logs and diagnostic context

Bridge must not expose arbitrary object mutation, unrestricted method calls, raw
business data, secrets, or privileged shortcuts.

The application-side bridge is a small C++/Qt module integrated with the Qt
application. QML should only provide stable `testId`/`objectName` values and
minimal page state. Test behavior should not be scattered across business QML
files.

## Required Security Controls

Bridge is allowed only when all controls are present:

- It is disabled in release builds.
- It is enabled only by explicit test configuration.
- It uses local WebSocket + JSON-RPC.
- It binds only to localhost.
- It requires a per-run random token or equivalent local authentication.
- It uses an action allowlist.
- It is read-only by default.
- It rejects cross-window or stale-window operations.
- It redacts logs and screenshots using the v3 evidence policy.
- It fails closed when page identity, target identity, visibility, enabled
  state, or postcondition cannot be proven.

## Page And Path Identification

Bridge should identify pages through explicit semantic state rather than visual
guessing.

Preferred signals:

1. Page root `testId` or `objectName`, such as `page.login`.
2. Current route, navigation stack top, or active view from the application
   navigation layer.
3. Stable key controls when legacy pages do not expose page identity.
4. Optional read-only business state, such as mode, selected item id, or count,
   only when it is safe to expose.

The runner should not infer a business path from raw object order alone. If
multiple paths are plausible and the next action mutates state, testing must
stop with a coverage gap or request review.

## Skill And Agent Loop

The accepted interaction model is:

```text
observe -> plan next action -> act -> observe -> verify
```

The skill is the main entry. It owns workflow, safety rules, templates, runner
invocation, and result interpretation. The initial optional SubAgents are
`scenario-explorer`, `safety-reviewer`, and `failure-diagnoser`. They may assist
with scenario exploration, safety review, or failure diagnosis. SubAgents are
not the bottom-level automation engine.

The skill or scenario-explorer SubAgent may accept a scenario such as "log in,
search for a record, and verify its status" and use bridge state plus authored
scenario artifacts to choose each step. In the MVP, it may operate the real
application, but only one step at a time and only for ordinary
username/password login plus low-risk or recoverable actions. Any write action
must use scenario-owned test data and declare either cleanup or a final-state
assertion. It must not blindly generate a complete script and run it without
observing intermediate state.

Exploration mode and regression mode are separate:

- Exploration mode may let the skill or a scenario-explorer SubAgent discover a
  path interactively through
  observe-plan-act loops.
- Regression mode must save successful paths as deterministic scenarios,
  flows, locators, and bridge targets under reviewed YAML v3 artifacts.

CI should run deterministic artifacts. Agent exploration is for authoring,
diagnosis, and repair, not for replacing reviewed CI truth.

## Validation Strategy

V3 uses two validation stages:

1. Deterministic fixture CI validates schema, fake bridge responses, runner
   behavior, agent observe-plan-act decisions, scenario export, and evidence
   handling.
2. Live Qt validation runs only after fixture gates pass. It connects to a real
   test-build Qt application through the authenticated bridge and proves the
   same scenarios against the real QML object tree and UI behavior.

Live validation is not optional for acceptance or release; it is sequenced after
fixture validation so protocol and runner defects are isolated first.

Scenarios reviewed with fixture evidence may run in fixture CI. They do not
count as release-ready or live-accepted until a matching live Qt run succeeds
and records a live success trace.

## Runner Behavior

The runner must record:

- selected lane
- bridge session id
- page identity
- target identity
- preconditions
- postconditions
- property reads
- screenshots or tree dumps captured on failure
- action trace
- coverage gaps and fallback reasons

Evidence defaults to redacted summaries. Failure evidence may include
restricted local screenshots, bridge tree dumps, and logs. Restricted evidence
is not CI-uploadable unless a sanitized derivative is produced.

## Implementation Order

1. Implement the v3 runner in Python.
2. Define the C++/Qt bridge module interface and QML `testId` conventions.
3. Implement the initial runner CLI: `validate`, `observe`, `act`, `explore`,
   `run`, `export`, and `review`.
4. Define v3 schema support for bridge locators and driver capabilities.
5. Add deterministic bridge fixtures before live bridge support.
6. Add bridge discovery from fixture trees.
7. Add bridge execution in fixture mode.
8. Add fixture CI gates for schema, runner behavior, scenario export, and
   evidence rules.
9. Add live bridge binding with local authentication and window identity.
10. Add required live Qt validation after fixture gates pass.
11. Add failure evidence: screenshot, bridge tree, page state, and action trace.
12. Add agent exploration mode that exports deterministic scenario drafts.
13. Add validation that reviewed bridge locators are present, scoped, and not
   used as hidden endpoints.

## Acceptance Criteria

- A QML page can be identified by `page.*` identity through bridge state.
- A bridge locator can be reviewed and used without UIA visibility.
- A failed bridge action emits page state, target identity, preconditions,
  postconditions, and restricted evidence.
- Bridge discovery can generate a reviewable locator suggestion.
- Natural-language exploration can execute observe-plan-act steps and export a
  deterministic scenario draft.
- Release builds cannot start the bridge.
- Validation fails when a bridge locator is unreviewed, unscoped,
  unauthenticated, or attempts unrestricted mutation.
- Fixture CI passes before live Qt validation starts.
- Live Qt validation passes before v3 is accepted for release use.
