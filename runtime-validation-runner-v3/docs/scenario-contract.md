# Scenario Contract

Status: Draft
Date: 2026-07-06

## Purpose

This document defines the deterministic scenario shape exported after v3 agent
exploration succeeds.

Natural-language execution is useful for authoring and diagnosis, but CI should
run reviewed deterministic YAML artifacts.

## Scenario Example

```yaml
apiVersion: runtime-validation-runner-v3/v1
kind: Scenario
metadata:
  id: LOGIN-SMOKE-001
  app: <app-id>
  owner: <owner-team>
  review:
    state: reviewed
    reviewer: <reviewer-id>

defaults:
  via: bridge

steps:
  - action: type
    target: login.username
    value:
      secretRef: username
  - action: type
    target: login.password
    value:
      secretRef: password
  - action: click
    target: login.submit
  - action: wait
    target: page.home
    property: visible
    equals: true

assertions:
  - type: page_equals
    page: page.home
```

Write scenarios must declare owned test data and cleanup or a final-state
assertion.

```yaml
testData:
  ownership:
    prefix: rvr-v3-${runId}
    namePolicy: alnum
    cleanup: required
  generated:
    recordName:
      stem: record
      maxLength: 48

cleanup:
  - action: delete_if_exists
    target: records.item
    match:
      name: ${testData.recordName}
```

`generated` values are non-sensitive names created once per `run`. Use
`value.generatedRef` to type one and `${testData.<name>}` in bridge locator
fields, cleanup matches, and assertion values. Do not put generated names in
runtime config, `.env`, or `secretRef`.

`testData.ownership.namePolicy` is `alnum-dash` by default. Set it to `alnum`
when the target backend permits only letters and digits; the generated prefix,
stem, and execution token then contain no separators.

## Locator Example

```yaml
apiVersion: runtime-validation-runner-v3/v1
kind: LocatorSet
metadata:
  app: <app-id>
  owner: <owner-team>

locators:
  login.submit:
    intent: Submit the login form.
    bridge:
      testId: login.submit
      role: button
      page: page.login
      review:
        state: reviewed
        reviewer: <reviewer-id>
```

## Rules

- Scenario steps use logical targets, not raw object paths or coordinates.
- `rightClick`, `doubleClick`, and `drag` are mutating scenario actions and
  always require postconditions. In a reviewed scenario they additionally
  require reviewed locators. Generated authoring drafts may reference generated
  locator candidates, but remain unreviewed and cannot bypass promotion gates.
  A `drag` step must declare finite numeric `deltaX` and `deltaY` fields with at
  least one non-zero component; a zero vector is invalid rather than a
  successful no-op.
- Use an explicit `wait` step when the next action depends on a child control
  becoming actionable after a parent surface is shown. The wait target must be
  the child control and must assert an allowlisted property such as `visible`
  or `enabled`; do not use fixed sleeps.
- Use `ensure` only to make a toggle-style parent action idempotent across
  retained live UI state. The ensure step declares its required
  `target`/`property`/`equals` condition and may contain only
  `whenFalse: { action: click, target: <logical-target> }`. When the condition
  is already true, the runner records the satisfied ensure and does not click;
  otherwise it performs the single click and verifies the ensure condition.
  For an `equals: true` visible condition, a bridge `target not found` result is
  treated as not visible so the allowed fallback can reveal the target.
  `ensure` is scenario-owned control flow and is not a SubAgent next action.
- Bridge locators must include page scope.
- Mutating steps require reviewed locators.
- MVP scenarios are limited to low-risk and recoverable workflows.
- Write scenarios must use scenario-owned test data.
- Write scenarios must declare cleanup or a final-state assertion that proves
  the data is recoverable and not polluting shared state.
- Secret values use `secretRef`, never inline literals.
- Non-sensitive scenario-owned names use `testData.generated` and
  `value.generatedRef`, never `secretRef`.
- Ordinary username/password login may use `secretRef` entries backed by
  runtime config `secrets`.
- MFA, CAPTCHA, and external identity challenge flows are out of scope for the
  MVP.
- Successful agent exploration exports generated drafts, not reviewed truth.
- The safety-reviewer SubAgent reviews generated artifacts for semantic risks.
- The runner `review` command is the only path that promotes generated
  artifacts to reviewed state.
- Promotion requires a successful trace, a safety-reviewer report with no
  blocking findings, and fixture or live bridge proof that reviewed locators are
  unique in their page scope.
- When review uses fixture proof, the scenario may run in fixture CI only. A
  matching live Qt success trace is required before the scenario can count as
  release-ready or live-accepted.
- Fixture transition effects are fixture-private implementation data. Scenarios
  continue to use logical targets and must not embed fixture locators or
  transition details.

## Agent Trace

Exploration should write an action trace that can be converted into scenario
drafts.

Trace entries should include:

- observed page
- visible semantic elements
- planned next action
- selected target
- reason for selection
- bridge command
- result
- postcondition
- evidence paths

The trace is diagnostic evidence. It is not itself the CI scenario contract.
