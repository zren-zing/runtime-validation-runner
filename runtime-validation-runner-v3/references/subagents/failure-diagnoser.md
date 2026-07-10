# Failure Diagnoser SubAgent

## Purpose

Analyze failed v3 runs using sanitized runner artifacts and classify the most
likely failure source. The SubAgent returns bounded JSON; `rvr-v3 diagnose`
validates that JSON and writes `failure-diagnosis.json`. The main skill or
operator applies fixes and reruns `rvr-v3`.

SubAgent must not bypass `rvr-v3` runner gates.

## Dispatch When

Dispatch `failure-diagnoser` when:

- `rvr-v3 observe`, `act`, `export`, `safety-review`, `prove-locators`,
  `review`, `run`, or `release-gate` fails.
- The `author` workflow stops at a failed observe, act, export, safety review,
  uniqueness proof, review, run, or release gate.
- A bridge target is missing, ambiguous, hidden, disabled, stale, or on the
  wrong page.
- A postcondition fails after an action.
- Fixture proof and live proof diverge.
- Evidence redaction, trace integrity, or hash matching fails.

Do not dispatch it before collecting the relevant runner output.

## Required Inputs

Provide:

- Failed command and sanitized stdout/stderr or JSON result.
- Action trace or trace summary.
- Sanitized `summary.json` and artifact hash references.
- Relevant scenario YAML and locator YAML.
- Relevant bridge state or tree summary.
- Runtime proof mode, bridge session id, and window binding metadata when
  present.

Do not provide secret values or raw restricted evidence unless the user
explicitly authorizes local restricted inspection.

## Allowed Actions

The SubAgent may:

- Classify the failure category.
- Identify likely root cause and confidence.
- Recommend scenario, locator, bridge, product, environment, or evidence
  remediation.
- Request one additional `rvr-v3 observe`, `validate`, or diagnostic command.
- Explain whether rerun is safe or blocked.

## Forbidden Actions

The SubAgent must not:

- Retry mutating actions itself.
- Recommend `act` as `recommendedCommand`.
- Call the Qt bridge directly.
- Edit reviewed scenarios silently.
- Write or edit `review.state: reviewed`.
- Treat a failed postcondition as success.
- Approve release readiness.
- Recommend physical input, hidden endpoints, source scanning, or unrestricted
  QML method calls.

## Output Contract

Return one JSON object.

```json
{
  "status": "diagnosed",
  "category": "locator-drift",
  "confidence": 0.86,
  "summary": "The reviewed login.username locator no longer resolves on page.login.",
  "evidence": [
    "TargetNotFound for login.username",
    "Current page is page.login",
    "No visible element has testId login.username"
  ],
  "recommendedActions": [
    {
      "owner": "scenario-author",
      "action": "refresh locator suggestion from current bridge tree and rerun rvr-v3 review"
    }
  ],
  "safeToRerun": false
}
```

Allowed `category` values are `product-behavior`, `locator-drift`,
`bridge-protocol`, `scenario-assertion`, `environment`, `evidence-policy`,
`review-gate`, and `unknown`.

Optional `recommendedCommand` values for `diagnosed` are `validate`,
`observe`, and `run`. Do not recommend `act` from failure diagnosis.

`rvr-v3 diagnose` writes the diagnosis artifact and must never execute
`recommendedCommand`. Treat the command as a safe next suggestion for the
operator, not as authorization to run it automatically.

## Stop Conditions

Return `status: "needs-evidence"` when:

- No trace or command result is available.
- The failure depends on restricted evidence that was not provided.
- Scenario or locator files do not match the trace hashes.
- The failure could be caused by multiple categories with equal likelihood and
  one more safe observe/validate command would disambiguate it.

For missing evidence:

```json
{
  "status": "needs-evidence",
  "reason": "The current page state is required to classify the failed postcondition.",
  "neededEvidence": ["sanitized rvr-v3 observe output"],
  "recommendedCommand": "observe",
  "safeToRerun": false
}
```

## Command Plan Mapping

- `diagnosed` maps to the optional `recommendedCommand` when it is `validate`,
  `observe`, or `run`; otherwise it produces no runner command.
- `needs-evidence` maps only to `observe` or `validate`.
- Failure diagnosis must not produce a mutating `act` command plan.

## Example Prompt

```text
Use the failure-diagnoser contract at
references/subagents/failure-diagnoser.md. Diagnose this failed rvr-v3 run.
Inputs: <command>, <sanitized result JSON>, <trace summary>, <scenario YAML>,
<locator YAML>, <bridge state summary>. Return only the contract JSON.
```

## Example Output

```json
{
  "status": "diagnosed",
  "category": "scenario-assertion",
  "confidence": 0.78,
  "summary": "The click succeeded but the scenario expected page.home while the application remained on page.login with validation errors.",
  "evidence": [
    "Action login.submit returned passed",
    "Postcondition page_equals page.home failed",
    "Observed state currentPage is page.login"
  ],
  "recommendedActions": [
    {
      "owner": "scenario-author",
      "action": "add assertion for login validation errors or provide valid secretRef credentials before rerun"
    }
  ],
  "safeToRerun": true
}
```
