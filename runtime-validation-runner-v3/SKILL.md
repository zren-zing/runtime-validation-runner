---
name: runtime-validation-runner-v3
description: Use when authoring, exploring, validating, running, reviewing, or diagnosing Qt/QML runtime validation scenarios through the v3 Testability Bridge; when working with rvr-v3, bridge fixtures, scenario YAML, locator YAML, runtime config, evidence bundles, review gates, release gates, or the scenario-explorer, safety-reviewer, and failure-diagnoser SubAgent contracts.
---

# Runtime Validation Runner V3

Use this skill as the main entry for Qt/QML runtime validation through the v3
Testability Bridge. Keep the runner as the automation engine and use SubAgents
only for bounded reasoning tasks.

## Rules

- Use `rvr-v3` for all bridge observation, action execution, review promotion,
  and release gating.
- SubAgents must not call the Qt bridge directly.
- SubAgents must not write `review.state: reviewed` directly.
- Only `rvr-v3 review` may promote generated artifacts.
- Keep the bridge test-build-only, loopback-only, token-protected, and
  release-build-disabled.
- Keep consumer artifacts under the consuming application's
  `runtime-validation/` directory and pass that path as `--automation-root`.
- Treat generated scenarios, locators, and traces as draft material until the
  deterministic review gate passes.
- Use fixture proof for CI and live proof for release readiness.
- Do not use hidden endpoints, source scanning, unrestricted QML method calls,
  full-desktop screenshots, physical input, or test-only business shortcuts.
- Store secrets through `secretRef` values backed by runtime config
  environment references. Never write secret values to traces, evidence,
  stdout, or committed files.

## Workflow

Use this default sequence for v3 work:

```powershell
rvr-v3 author --automation-root <root> --goal "<goal>" --locators <locators> --runtime-config <runtime-config> --fixture <fixture> --output-dir build/rvr-v3 --generated-output-dir generated --subagent-script <subagent-script.jsonl>
```

When no reviewed locator catalog exists yet, use bootstrap mode:

```powershell
rvr-v3 author --automation-root <root> --goal "<goal>" --bootstrap-locators --runtime-config <runtime-config> --fixture <fixture> --output-dir build/rvr-v3 --generated-output-dir generated --subagent-script <subagent-script.jsonl>
```

The skill runtime adapter may omit this CLI fixture adapter parameter when it
dispatches real SubAgents directly; bare CLI/CI uses --subagent-script.

Manual validate/observe/act/export/review/run commands remain reference/debug
surfaces:

```powershell
rvr-v3 validate --automation-root <root> --scenario <scenario-yaml> --locators <locators-yaml> --runtime-config <runtime-config-yaml>
rvr-v3 observe --automation-root <root> --fixture <bridge-fixture.json> --output-dir <output-dir> --json
rvr-v3 bootstrap-locators --automation-root <root> --fixture <bridge-fixture.json> --output-dir <generated-output-dir> --json
rvr-v3 explore --automation-root <root> --goal "<goal>" --locators <locators-yaml> --fixture <bridge-fixture.json> --output-dir <output-dir>
rvr-v3 export --automation-root <root> --trace <trace-json> --output-dir <output-dir>
rvr-v3 safety-review --automation-root <root> --scenario <generated-scenario-yaml> --locators <generated-locators-yaml> --trace <trace-json> --subagent-report <safety-report-json> --output-dir <review-output-dir> --json
rvr-v3 diagnose --automation-root <root> --failure-context <failure-context-json> --subagent-report <diagnosis-json> --output-dir <diagnostics-output-dir> --json
rvr-v3 prove-locators --automation-root <root> --scenario <generated-scenario-yaml> --locators <generated-locators-yaml> --fixture <bridge-fixture.json> --output-dir <review-output-dir> --json
rvr-v3 review --automation-root <root> --scenario <generated-scenario-yaml> --locators <generated-locators-yaml> --safety-report <safety-report-json> --trace <trace-json> --uniqueness-proof <uniqueness-proof-json>
rvr-v3 run --automation-root <root> --scenario <reviewed-scenario-yaml> --locators <reviewed-locators-yaml> --runtime-config <runtime-config-yaml> --fixture <bridge-fixture.json> --output-dir <output-dir>
rvr-v3 run --automation-root <root> --scenario <reviewed-scenario-yaml> --locators <reviewed-locators-yaml> --runtime-config <runtime-config-yaml> --bridge-url ws://127.0.0.1:<port> --token-env <ENV_NAME> --bridge-session-id <id> --window-binding <binding> --proof-mode live --output-dir <output-dir>
rvr-v3 release-gate --automation-root <root> --scenario <reviewed-scenario-yaml> --locators <reviewed-locators-yaml> --runtime-config <runtime-config-yaml> --fixture <bridge-fixture.json> --output-dir <output-dir>
rvr-v3 release-gate --automation-root <root> --scenario <reviewed-scenario-yaml> --locators <reviewed-locators-yaml> --runtime-config <runtime-config-yaml> --fixture <bridge-fixture.json> --output-dir <output-dir> --live-success-record <live-success-record-json> --require-live
```

Use `validate` before `run`, `review`, or `release-gate`. Use `observe` and
`act` for single-step diagnosis. Use `author` as the primary natural-language
SubAgent workflow for generated drafts; in the fixture lane it can bootstrap
locator candidates from the current tree, exports drafts,
requests `safety-reviewer`, writes `safety-review-report.json`, then generates
`uniqueness-proof.json` only when safety status is `passed`, and returns
`safetyReportPath` plus `proofPath`. If author fails at observe, act, export,
safety review, uniqueness proof, review, run, or release gate, dispatch
`failure-diagnoser`, write `diagnostics/failure-diagnosis.json`, and stop; do
not auto-run a diagnosis `recommendedCommand`. Use `explore` only as deterministic
fixture smoke for the legacy one-step planner; use `run` for reviewed
regression scenarios. Fixture `run` is the authoring and CI proof lane and
writes `releaseReady: false`; live bridge `run` is the release-readiness lane
and writes `releaseReady: true` only after passed execution against the current
scenario and locator hashes.

Manual `safety-review` and `prove-locators` are reference/debug surfaces for
producing current artifacts before `review`. The safety report is hash-bound to
the current trace, scenario, and locators; the review gate rejects stale
scenario or locator hashes and does not require proof for unused locators.
`bootstrap-locators` writes `generated-locator-candidates.yaml` with every
candidate marked `generated`; it never promotes locators to reviewed. Use
`prove-locators` plus `review` before treating any bootstrap candidate as
reviewed CI truth.

## Skill runtime adapter contract

When real SubAgent capability is available, do not pass arbitrary LLM text to
the CLI. Use this handshake:

1. Read the current `author` workflow state from the runner transcript.
2. Dispatch `scenario-explorer` with the sanitized observation and user goal.
3. Pass only the returned JSON object to the runner contract layer.
4. Let the runner validate JSON and execute the bounded command plan.
5. Repeat until complete or blocked.
6. After export, dispatch `safety-reviewer` with the generated scenario,
   generated locators, trace, manifest, and current hash values.
7. Pass only the returned `SafetyReviewReport` JSON to `rvr-v3 safety-review`.
8. On any failed author gate, dispatch `failure-diagnoser` with sanitized
   failure context and pass only the returned JSON to `rvr-v3 diagnose`.

The deterministic `--subagent-script` adapter is for fixture tests and CI. The
skill runtime owns live SubAgent dispatch and must use the same JSON contract.
In static JSONL fixture scripts, safety reviewer responses may use the
`__RVR_V3_TRACE_HASH__`, `__RVR_V3_SCENARIO_HASH__`, and
`__RVR_V3_LOCATOR_HASH__` placeholders; the adapter resolves them from the
current safety-reviewer prompt.

## SubAgent Dispatch

Read the matching contract before dispatching a SubAgent. Pass raw runner
artifacts and the user goal, not hidden expected answers.

- For natural-language path authoring, read
  `references/subagents/scenario-explorer.md`.
- For semantic safety review before promotion, read
  `references/subagents/safety-reviewer.md`.
- For failed runs, bridge mismatches, locator drift, or environment failures,
  read `references/subagents/failure-diagnoser.md`.

SubAgent outputs are advisory inputs. Validate their output structure before
feeding it into `rvr-v3`. Do not treat SubAgent text as proof of successful
execution, locator uniqueness, safety approval, or release readiness.
When a SubAgent output validates, convert it to a command plan through the
contract layer. The command plan names the next `rvr-v3` command and required
options, but the main skill or operator still invokes the command explicitly.

## Resource Navigation

- `docs/bridge-contract.md`: bridge JSON-RPC and safety boundaries.
- `docs/scenario-contract.md`: scenario, locator, review, and evidence shape.
- `docs/runner-cli.md`: command responsibilities and common options.
- `docs/consumer-artifact-layout.md`: consuming project layout.
- `docs/subagent-roles.md`: background role rationale.
- `templates/`: starter scenario, locator, runtime config, and bridge fixture.
- `bridge/`: guarded C++/Qt test-build bridge skeleton.

Load only the resource needed for the current task. For command syntax, prefer
`docs/runner-cli.md`. For schema questions, prefer `docs/scenario-contract.md`
and `docs/bridge-contract.md`.

## Verification

For skill packaging changes, run:

```powershell
python C:/Users/HP/.codex/skills/.system/skill-creator/scripts/quick_validate.py runtime-validation-runner-v3
cd runtime-validation-runner-v3
python -m pytest tests/test_skill_architecture.py -q
python -m pytest tests -q
```
