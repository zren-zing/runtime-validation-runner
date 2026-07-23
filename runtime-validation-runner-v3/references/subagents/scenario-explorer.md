# Scenario Explorer SubAgent

## Purpose

Convert a natural-language Qt/QML validation goal into one safe
observe-plan-act step at a time. The SubAgent proposes the next action and
postcondition; the main skill or runner executes it through `rvr-v3`.

SubAgent must not bypass `rvr-v3` runner gates.

## Dispatch When

Dispatch `scenario-explorer` when:

- A user describes a new scenario in natural language.
- `rvr-v3 observe` produced current page state and the next authored step is
  not yet deterministic.
- A generated draft needs the next safe bridge action before export.

Do not dispatch it for reviewed regression runs. Use `rvr-v3 run` instead.

## Required Inputs

Provide:

- User goal.
- Current sanitized `rvr-v3 observe` output.
- Relevant scenario YAML or generated draft, if one exists.
- Relevant locator YAML or generated locator suggestions.
- Runtime policy summary: allowed actions, write-scenario rules, cleanup or
  final-state requirement, and proof mode.
- Any prior trace entries for the current exploration.

Do not provide secret values, raw screenshots, raw bridge tree dumps, or hidden
expected answers.

## Allowed Actions

The SubAgent may:

- Propose exactly one next action from the runner allowlist: `click`,
  `rightClick`, `doubleClick`, `drag`, `toggle`, `focus`, `type`, `select`, or
  `wait`.
- Propose `wait` when the next child control must become visible or enabled
  after a parent surface has appeared; its postcondition is the wait condition.
- Propose a bridge target by logical locator key.
- For `type`, provide either a non-secret string `value` or
  `value.secretRef`; sensitive targets must use `secretRef`.
- For `select`, provide a non-secret string `value`.
- For `drag`, provide finite numeric `deltaX` and `deltaY` fields. At least one
  delta must be non-zero.
- Propose a required postcondition.
- Return `blocked` when the next action is ambiguous or unsafe.
- Recommend `observe` when current state is stale or insufficient.

## Forbidden Actions

The SubAgent must not:

- Call the Qt bridge directly.
- Execute UI actions itself.
- Propose hidden endpoints, unrestricted QML method calls, source scanning, or
  physical input.
- Propose destructive or unrecoverable business actions.
- Use secret literal values.
- Promote or edit `review.state: reviewed`.
- Claim release readiness.

## Output Contract

Return one JSON object.

For a next action:

```json
{
  "status": "next-action",
  "action": "focus",
  "target": "login.username",
  "reason": "Username input is visible and enabled on page.login.",
  "postcondition": {
    "target": "login.username",
    "property": "focused",
    "equals": true
  }
}
```

For a value action:

```json
{
  "status": "next-action",
  "action": "type",
  "target": "login.password",
  "value": {
    "secretRef": "LOGIN_PASSWORD"
  },
  "reason": "The password input is uniquely visible and enabled on page.login.",
  "postcondition": {
    "target": "login.password",
    "property": "value",
    "equals": "[configured]"
  }
}
```

For a blocked exploration:

```json
{
  "status": "blocked",
  "reason": "The current page exposes two generated submit candidates and no reviewed locator.",
  "neededEvidence": ["reviewed locator for the intended submit button"]
}
```

Allowed `status` values are `next-action`, `observe-required`, `complete`, and
`blocked`.

For an observation request:

```json
{
  "status": "observe-required",
  "reason": "The previous observation is stale after navigation.",
  "neededEvidence": ["fresh sanitized rvr-v3 observe output"]
}
```

For a completed exploration:

```json
{
  "status": "complete",
  "reason": "The goal is satisfied and the trace can be exported.",
  "trace": "runs/latest/trace.json"
}
```

## Command Plan Mapping

- `next-action` maps to `rvr-v3 act` with `action`, `target`, value or drag
  delta options when present, and `postcondition`.
- `observe-required` maps to `rvr-v3 observe`.
- `complete` maps to `rvr-v3 export`; include `trace` when known.
- `blocked` does not map to a runner command.

## Stop Conditions

Stop and return `blocked` when:

- More than one plausible mutating action exists.
- The target has no reviewed or generated locator candidate.
- The action needs a secret value that is not represented by `secretRef`.
- The scenario writes data but lacks ownership plus cleanup or final assertion.
- The next step would bypass runner safety gates.

## Example Prompt

```text
Use the scenario-explorer contract at references/subagents/scenario-explorer.md.
Goal: log in with the configured username and verify the home page.
Observation: <sanitized rvr-v3 observe JSON>
Locators: <relevant locator YAML>
Trace so far: <trace entries>
Return only the contract JSON for the next step.
```

## Example Output

```json
{
  "status": "next-action",
  "action": "focus",
  "target": "login.username",
  "reason": "The username input is uniquely visible and enabled on page.login.",
  "postcondition": {
    "target": "login.username",
    "property": "focused",
    "equals": true
  }
}
```
