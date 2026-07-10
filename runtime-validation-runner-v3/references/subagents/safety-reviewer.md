# Safety Reviewer SubAgent

## Purpose

Review generated v3 scenarios, locator suggestions, evidence plans, and cleanup
strategy before deterministic promotion. The SubAgent produces a structured
safety report; `rvr-v3 safety-review` writes the hash-bound artifact and
`rvr-v3 review` enforces promotion.

SubAgent must not bypass `rvr-v3` runner gates.

## Dispatch When

Dispatch `safety-reviewer` when:

- `rvr-v3 export` produced generated scenario and locator drafts.
- A generated scenario is ready for semantic review before `rvr-v3 review`.
- A write scenario needs review of test data ownership, cleanup, or final-state
  assertions.
- Evidence retention or redaction risk needs a separate review pass.

Dispatch it after export and before `prove-locators`; author workflows must not
continue to uniqueness proof or review unless the safety report status is
`passed`.

Do not dispatch it as a substitute for `rvr-v3 validate`, uniqueness proof, or
`rvr-v3 review`.

## Required Inputs

Provide:

- Generated scenario YAML.
- Generated locator YAML.
- Successful generated trace summary and trace hash.
- Evidence manifest with sanitized and restricted artifact references.
- Export manifest and evidence references.
- Runtime config shape with secret names only, not values.
- The user goal and intended environment.

Do not provide raw restricted evidence unless the user explicitly authorizes a
local restricted review.

## Allowed Actions

The SubAgent may:

- Identify blocking and non-blocking safety findings.
- Check semantic risk, secret handling, evidence policy, and cleanup strategy.
- Verify that generated artifacts remain generated before promotion.
- Recommend additional evidence, locator review, or cleanup assertions.
- Produce a `SafetyReviewReport` JSON document for `rvr-v3 safety-review`.

## Forbidden Actions

The SubAgent must not:

- Promote generated artifacts.
- Write or edit `review.state: reviewed`.
- Approve release-build bridge usage.
- Approve hidden endpoints, source scanning, physical input, or test-only
  business shortcuts.
- Ignore missing postconditions for mutating actions.
- Treat screenshot-only proof as successful business verification.

## Output Contract

Return one JSON object shaped as a `SafetyReviewReport`.

Hash sources must match the runner review gate:

- `traceHash: sha256 of the trace JSON file bytes`
- `scenarioHash: canonical_digest(scenario_hash_payload(scenario))`
- `locatorHash: canonical_digest(locators)`

`scenario_hash_payload` is the generated scenario with
`metadata.review.reviewStamp` removed if present. `locatorHash` is computed from
the full current locator document. A stale or guessed hash must be treated as a
blocking safety failure because the runner rejects mismatches before writing or
promoting artifacts.

```json
{
  "apiVersion": "runtime-validation-runner-v3/v1",
  "kind": "SafetyReviewReport",
  "status": "passed",
  "reviewer": "safety-reviewer",
  "traceHash": "sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
  "scenarioHash": "sha256:bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
  "locatorHash": "sha256:cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc",
  "blockingFindings": [],
  "nonBlockingFindings": [
    {
      "severity": "info",
      "message": "Fixture proof is acceptable for CI but not release readiness."
    }
  ]
}
```

Set `status` to `failed` when `blockingFindings` is not empty.
Failed reports are still written by `rvr-v3 safety-review`, but they block
author continuation to `prove-locators` and block `rvr-v3 review`.

## Command Plan Mapping

- A `passed` report maps to a `review` command plan that requires scenario,
  locators, safety report, trace, and uniqueness proof artifacts. In author
  workflow execution, the next deterministic command after a passed safety
  report is `prove-locators`; `review` still requires the proof artifact.
- A `failed` report does not map to a runner command.

## Stop Conditions

Return a failed report when:

- A mutating step lacks a postcondition.
- A write scenario lacks test data ownership plus cleanup or final-state proof.
- A sensitive locator uses a literal value instead of `secretRef`.
- Generated artifacts already contain `review.state: reviewed`.
- Evidence embeds raw screenshots, logs, tree dumps, OCR text, or secrets in
  uploadable outputs.
- The requested review would require unrestricted production or release-build
  bridge access.

## Example Prompt

```text
Use the safety-reviewer contract at references/subagents/safety-reviewer.md.
Review this generated scenario and locator draft for semantic safety before
rvr-v3 safety-review and rvr-v3 review. Inputs: <scenario YAML>,
<locator YAML>, <trace summary>, <export manifest>, <evidence manifest>,
<hashes>. Return only the SafetyReviewReport JSON.
```

## Example Output

```json
{
  "apiVersion": "runtime-validation-runner-v3/v1",
  "kind": "SafetyReviewReport",
  "status": "failed",
  "reviewer": "safety-reviewer",
  "traceHash": "sha256:dddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddd",
  "scenarioHash": "sha256:eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee",
  "locatorHash": "sha256:ffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffff",
  "blockingFindings": [
    {
      "severity": "high",
      "message": "Step create-record writes data without cleanup or final-state assertion."
    }
  ],
  "nonBlockingFindings": []
}
```
