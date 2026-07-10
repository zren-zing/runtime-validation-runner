# SubAgent Roles

Status: Draft
Date: 2026-07-06

## Purpose

This document defines the optional SubAgent roles for
`runtime-validation-runner-v3`.

The v3 skill remains the main entry. The Python runner and Qt bridge remain the
automation engine. SubAgents assist with reasoning tasks and must not bypass
runner safety gates.

## Roles

### scenario-explorer

Purpose:

- Convert a natural-language goal into one observe-plan-act step at a time.
- Use runner observations, bridge state, and reviewed scenario artifacts.
- Stop when the next action is ambiguous or outside policy.
- Produce an action trace and scenario draft after successful exploration.

Not allowed:

- Blindly run a full scenario without observation.
- Execute destructive or unrecoverable actions.
- Bypass runner preconditions or postconditions.

### safety-reviewer

Purpose:

- Review generated scenarios, locators, evidence plans, and cleanup strategy.
- Check secret handling, screenshot/tree/log retention, and test data ownership.
- Verify low-risk/recoverable scope before a scenario is promoted to reviewed.
- Produce a review report consumed by the runner `review` command.
- Identify whether trace evidence or locator uniqueness proof is missing.

Not allowed:

- Promote generated artifacts without evidence.
- Directly write `review.state: reviewed`.
- Approve release-build bridge usage.
- Approve hidden endpoints, source scanning, or test-only business shortcuts.

### failure-diagnoser

Purpose:

- Analyze failed runs using action traces, bridge state, screenshots, reduced
  trees, and logs.
- Classify failures as product behavior, locator drift, bridge protocol issue,
  scenario assertion issue, or environment issue.
- Recommend map, scenario, bridge, or product remediation.

Not allowed:

- Retry mutating actions without policy approval.
- Treat screenshot-only proof as a successful business assertion.
- Edit reviewed scenarios silently.
