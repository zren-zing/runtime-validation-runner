---
name: runtime-validation-runner-v3
description: Use when authoring, exploring, validating, running, reviewing, or diagnosing Qt/QML runtime validation scenarios through the v3 Testability Bridge; when working with rvr-v3, bridge fixtures, scenario YAML, locator YAML, runtime config, evidence bundles, review gates, release gates, or the scenario-explorer, safety-reviewer, and failure-diagnoser SubAgent contracts.
---

# Runtime Validation Runner V3

Use this skill as the only entry point for Qt/QML runtime validation through
the v3 Testability Bridge. Keep the bundled `scripts/rvr_v3.py` runner as the
automation engine. Use SubAgents only for bounded reasoning, and pass their
JSON through the runner contract layer before acting on it.

## Rules

- Use `python scripts/rvr_v3.py` from this skill directory for bridge
  observation, action execution, generated artifact export, semantic safety
  artifact writing, locator proof, review promotion, deterministic runs,
  diagnosis artifacts, and release gates.
- SubAgents must not call the Qt bridge directly.
- SubAgents must not write `review.state: reviewed` directly.
- Only `rvr-v3 review` may promote generated artifacts.
- Keep the bridge test-build-only, loopback-only, token-protected, and
  release-build-disabled.
- Keep consumer-owned scenarios, locators, fixtures, runtime config, traces,
  evidence, and generated artifacts under the consuming application's
  `runtime-validation/` directory. Pass that directory as `--automation-root`.
- Treat generated scenarios, generated locators, generated traces, bootstrap
  locator candidates, SubAgent reports, and diagnostic reports as draft or
  advisory material until the relevant deterministic runner gate accepts them.
- Use fixture proof for authoring and CI. Use live bridge proof for release
  readiness; fixture proof must not set `releaseReady: true`.
- Store secret values only through `secretRef` entries backed by runtime config
  environment references. Never write secret values to traces, evidence,
  stdout, generated YAML, committed files, or SubAgent prompts.
- Generate scenario-owned non-sensitive names through `testData.generated` and
  reference them with `generatedRef` or `${testData.<name>}`. Do not use
  `secretRef`, `.env`, or fixed instance names for groups, policies, presets,
  favorites, or other lifecycle test data.
- Do not use hidden endpoints, source scanning, unrestricted QML method calls,
  full-desktop screenshots, physical input, or test-only business shortcuts.
- Do not automate CAPTCHA, MFA, or external identity challenges. Test
  environments must disable those challenges, provide deterministic fixture
  proof, or the live run must stop as blocked with evidence.
- Prefer action locators that include `testId`, `role`, and `page`. When
  visible controls duplicate a `testId`, include `role` or another stable
  scope; ambiguity is a runner failure, not a reason to guess.
- Treat natural-language goals as incomplete workflow descriptions. Drive live
  validation through observe -> understand -> act -> feedback loops, and handle
  prompts, loading states, recoverable errors, lock screens, and similar
  intermediate states as explicit branches.
- When an action reveals a parent surface and the next action targets one of
  its children, keep the parent postcondition and add an explicit scenario
  `wait` step for the child control's `visible` and, when relevant, `enabled`
  state. Do not use fixed sleeps or infer child readiness from parent visibility.
- For live UI actions, do not use OS-level physical input or desktop-wide
  injection. Bridge actions may use in-process, bound-window Qt events only
  when a safer semantic action does not trigger the real application behavior,
  and the trace should record the dispatch mode.
- Treat redacted application logs and API request/response outcomes as
  first-class live evidence alongside bridge `state`, `tree`, action result,
  and postcondition evidence.

## Runtime configuration preflight

Run this preflight before `author` or `act` needs a `secretRef`, and before
every live `run`. Use these fixed consumer-owned paths:

- actual runtime config: `<automation-root>/config/runtime.yaml`
- local values: `<automation-root>/.env`
- committed runtime example: `<automation-root>/config/runtime.example.yaml`
- committed env example: `<automation-root>/config/runtime.env.example`

Treat `templates/runtime.example.yaml` and
`templates/runtime.env.example` as the canonical inventory of preconfigurable
fields. On first use, run:

```powershell
python scripts/rvr_v3.py config --automation-root <root> --init
```

This materializes missing consumer examples and actual files without
overwriting existing files, and ensures `.env` plus `config/runtime.yaml` are
ignored. Status 0 means materialization succeeded; the copied values may still
need local configuration.

Before execution, inspect readiness without changing files with
`python scripts/rvr_v3.py config --automation-root <root> --runtime-config config/runtime.yaml --json`.

Read-only status is nonzero while required inventory values are missing,
empty, malformed, or placeholders. Live `run` automatically enforces the same
operation-specific preflight before constructing the bridge backend. `act
--secret-ref` rejects missing or placeholder secret values before dispatch.

## Live client and bridge lifecycle

Live proof requires a Debug/test-build client with the RVR bridge enabled. The
runner does not start the client implicitly. From the consuming repository
root, load only the required local environment keys, set the bridge port and
session, then launch the Debug executable:

```powershell
$envFile = Get-Content runtime-validation/.env
$tokenLine = $envFile | Where-Object { $_ -match '^RVR_CURRENT_TOKEN=' } | Select-Object -First 1
if ($null -eq $tokenLine) { throw 'RVR_CURRENT_TOKEN is missing from runtime-validation/.env' }
$env:RVR_CURRENT_TOKEN = $tokenLine.Substring('RVR_CURRENT_TOKEN='.Length).Trim()
$env:RVR_V3_BRIDGE_PORT = '28968'
$env:RVR_V3_BRIDGE_SESSION_ID = 'rvr-v3-session'
$client = Start-Process `
  -FilePath "$PWD/out/build/ninja-debug/bin/UnifiedClientPro.exe" `
  -WorkingDirectory "$PWD/out/build/ninja-debug/bin" `
  -WindowStyle Normal -PassThru
```

Use `-WindowStyle Hidden` for unattended runs. Never print the token or put it
in a command argument. Verify the loopback listener, perform one read-only
`observe`, and only then run mutating live steps. If the bridge is unavailable,
record a blocked live result; do not fall back to physical input or guessed
locators. Always close the client after validation:

```powershell
if ($client -and (Get-Process -Id $client.Id -ErrorAction SilentlyContinue)) {
  Stop-Process -Id $client.Id -Force
}
```

When a reviewed scenario already exists under `scenarios/` and `locators/`,
reuse those canonical files instead of re-authoring them. The login smoke path
is already canonical; verify its live result rather than solidifying it again.

Present one concise setup summary grouped by destination. The runtime config
group includes `bridge.url`, `bridge.tokenEnv`, `bridge.bridgeSessionId`,
`bridge.windowBinding`, `secrets.<name>.env`, `evidence.logs.rootEnv`, and log
source `pathEnv` / `globEnv` / `bridge` entries. The local env group includes
the referenced bridge token, username, password, external client log root,
log path, and log glob environment keys.

Check only whether required keys are absent, empty, or still placeholders, and
report only missing key names. Never echo `.env` values, place them in command
arguments, or include them in prompts, traces, evidence, generated artifacts,
or SubAgent inputs. Do not ask the user to paste secret values into chat;
instruct them to edit `<automation-root>/.env` locally or provide the same keys
through CI or a secret manager.

Required keys depend on the operation: live bridge fields for live proof,
every environment key referenced by a scenario `secretRef`, and every
environment key referenced by an enabled file or glob log source. If a
required key is missing, stop before any live mutation and show the file path
plus missing key names. Once both actual files are ready, reuse them silently
on later runs and repeat setup only when a newly required key is missing.

## Workflow

Use `author` as the primary natural-language SubAgent workflow for generated
drafts. If reviewed locators already exist, start with:

```powershell
python scripts/rvr_v3.py author --automation-root <root> --goal "<goal>" --locators <locators> --runtime-config <runtime-config> --fixture <fixture> --output-dir build/rvr-v3 --generated-output-dir generated --subagent-script <subagent-script.jsonl>
```

When no reviewed locator catalog exists yet, bootstrap generated locator
candidates from the current bridge tree:

```powershell
python scripts/rvr_v3.py author --automation-root <root> --goal "<goal>" --bootstrap-locators --runtime-config <runtime-config> --fixture <fixture> --output-dir build/rvr-v3 --generated-output-dir generated --subagent-script <subagent-script.jsonl>
```

The skill runtime adapter may omit this CLI fixture adapter parameter when it
dispatches real SubAgents directly; bare CLI/CI uses --subagent-script.

Manual validate/observe/act/export/review/run commands remain reference/debug
surfaces. Read `docs/runner-cli.md` before using those commands or any command
option not shown above. Do not copy the CLI reference into this entry file.

Always report the consolidation decision after `author`, `explore`, or live path validation.
Report one consolidation decision and then stop exploring unless new evidence
is needed:

- `Can solidify`: the path has successful execution evidence, safety status is
  `passed`, locator uniqueness proof exists, and no review gate blockers
  remain; recommend solidifying it with `rvr-v3 review` and include the
  scenario, locator, trace, safety report, and proof paths needed for that
  command.
- `Cannot solidify yet`: explain why it cannot be solidified yet and list the
  concrete blockers, such as blocked exploration, failed or missing safety
  review, missing or stale trace, missing or failed uniqueness proof, ambiguous
  locator, missing postcondition, missing cleanup/final-state assertion,
  unsupported CAPTCHA/MFA/external identity challenge, or live proof still
  required for release readiness.

Avoid endless exploration loops. Once a user goal has produced a repeatable
draft path, either recommend solidification or report the specific blockers
preventing solidification before doing more exploration.

### Post-review consumer canonicalization

`rvr-v3 review` promotes the supplied scenario and locator documents in place;
it does not move files out of `generated/`. After review succeeds, complete the
consumer-owned solidification step before reporting the path as solidified:

1. Place the reviewed scenario under `<automation-root>/scenarios/`.
2. Place the matching reviewed locator set under `<automation-root>/locators/`.
3. When the consumer repository already tracks per-scenario sanitized review
   traces, place the exact successful trace referenced by `reviewStamp.traceHash`
   under `<automation-root>/traces/`. Never copy raw, restricted, or unsanitized
   live evidence there.
4. Keep live results, feedback bundles, diagnoses, and restricted evidence in
   the ignored build/evidence area; they are proof records, not canonical CI
   inputs.
5. Verify the canonical scenario, locator, and tracked trace hashes before
   reporting completion. Fixture-reviewed canonical scenarios remain
   `releaseReady: false` until the same scenario and locator hashes pass live.

Treat `scenarios/` and `locators/` as the consumer's canonical reusable inputs.
Treat `generated/` as the authoring/export workspace even when `review` has
written reviewed metadata into files there; do not leave reviewed files there
as the only copy of a supposedly solidified path.

For release readiness, first run reviewed scenarios in fixture mode for CI
proof, then run the same reviewed scenario and current locator hashes against
the live bridge:

```powershell
python scripts/rvr_v3.py run --automation-root <root> --scenario <reviewed-scenario-yaml> --locators <reviewed-locators-yaml> --runtime-config <runtime-config-yaml> --bridge-url ws://127.0.0.1:<port> --token-env <ENV_NAME> --bridge-session-id <id> --window-binding <binding> --proof-mode live --output-dir <output-dir>
```

For every live mutating step, preserve a feedback bundle containing the
requested action, bridge action result, post-action state/tree, relevant
redacted app log tail, relevant API outcome when available, and declared
postcondition. If UI state and log/API feedback disagree, preserve both and
diagnose the combined evidence instead of making a UI-only pass/fail decision.

## Skill runtime adapter contract

When real SubAgent capability is available, do not pass arbitrary LLM text to
the CLI. Use this handshake:

1. Read the current `author` workflow state from the runner transcript.
2. Dispatch `scenario-explorer` with sanitized observation, prior trace
   summary, relevant locator draft, runtime policy summary, and user goal.
3. Pass only the returned JSON object to the runner contract layer.
4. Let the runner validate JSON and execute the bounded command plan.
5. Repeat until complete or blocked.
6. After export, dispatch `safety-reviewer` with the generated scenario,
   generated locators, trace, evidence manifest, export manifest, user goal,
   intended environment, and current hash values.
7. Pass only the returned `SafetyReviewReport` JSON to `rvr-v3 safety-review`.
8. Generate locator uniqueness proof only after safety status is `passed`.
9. On any failed author gate, dispatch `failure-diagnoser` with sanitized
   failure context and pass only the returned JSON to `rvr-v3 diagnose`.

SubAgent outputs are advisory inputs. Validate their output structure before
feeding it into `rvr-v3`. Do not treat SubAgent text as proof of successful
execution, locator uniqueness, safety approval, review promotion, or release
readiness. When a SubAgent output validates, convert it to a command plan
through the contract layer; the main skill or operator still invokes the
runner command explicitly.

## SubAgent Dispatch

Read the matching contract before dispatching a SubAgent. Pass raw sanitized
runner artifacts and the user goal, not hidden expected answers.

- For natural-language path authoring, read
  `references/subagents/scenario-explorer.md`.
- For semantic safety review before promotion, read
  `references/subagents/safety-reviewer.md`.
- For failed runs, bridge mismatches, locator drift, evidence failures, review
  gate failures, or environment failures, read
  `references/subagents/failure-diagnoser.md`.

## Resource Navigation

- `docs/runner-cli.md`: read for command responsibilities, options, backend
  selection, and current command list.
- `docs/scenario-contract.md`: read for scenario YAML, locator YAML, review
  state, evidence shape, cleanup, and secretRef rules.
- `docs/bridge-contract.md`: read for bridge JSON-RPC, action/property
  allowlists, target identity, live action dispatch, evidence, and security
  boundaries.
- `docs/fixture-contract.md`: read when authoring deterministic fixture
  transitions, cross-target effects, or repeatable boolean toggle effects.
- `docs/consumer-artifact-layout.md`: read when setting up or inspecting a
  consuming application's `runtime-validation/` directory.
- `references/subagents/*.md`: read the specific role contract before
  dispatching that SubAgent or validating example JSON.
- `templates/`: use the runtime templates as the first-use configuration
  inventory; the remaining files are starter examples only. `author
  --bootstrap-locators` can generate drafts without manual generated-artifact
  preparation.
- `bridge/`: use for the guarded C++/Qt test-build bridge skeleton.
- `docs/implementation-plan-v2.md`: use as implementation history and coverage
  map, not as the operator workflow.
- `docs/implementation-plan.md`: treat as a superseded draft.

Load only the resource needed for the current task. Prefer `docs/runner-cli.md`
for command syntax, `docs/scenario-contract.md` for artifact schema questions,
and `docs/bridge-contract.md` for bridge behavior or security questions.

## Verification

For skill packaging changes, run:

```powershell
cd runtime-validation-runner-v3
python scripts/quick_validate.py .
python -m pytest tests/test_skill_architecture.py -q
python -m pytest tests/test_subagent_contracts.py -q
python -m pytest tests -q
```
