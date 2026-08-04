# Runner CLI

Status: Draft
Date: 2026-07-06

## Purpose

This document defines the first `runtime-validation-runner-v3` Python runner
CLI shape.

The CLI is intentionally small. It provides enough surface to validate the
bridge contract, support observe-plan-act exploration, run deterministic
scenarios, and export reviewed artifacts.

## Invocation

The runner is a bundled skill script, not a separately installed Python
package. Invoke it from the skill directory:

```powershell
python scripts/rvr_v3.py <command> [options]
```

The parser still uses `rvr-v3` as its program name in help and diagnostics, but
operators should not rely on a globally installed `rvr-v3` console script.

## Command Set

The first CLI has fourteen commands:

<!-- COMMANDS:START -->
```text
config
validate
observe
act
bootstrap-locators
author
explore
run
export
prove-locators
safety-review
diagnose
review
release-gate
```
<!-- COMMANDS:END -->

## config

Materialize or inspect project-local runtime configuration without printing
configuration values.

First use:

```powershell
python scripts/rvr_v3.py config --automation-root <root> --init
```

This creates missing `config/runtime.yaml`, `.env`,
`config/runtime.example.yaml`, and `config/runtime.env.example` files without
overwriting existing files. It also adds `.env` and `config/runtime.yaml` to
the consumer root `.gitignore`. Successful materialization exits with status
0 even when the newly copied files still contain placeholders.

Read-only status:

```powershell
python scripts/rvr_v3.py config --automation-root <root> --runtime-config config/runtime.yaml --json
```

Status exits with 0 only when the known inventory is configured. Missing,
empty, invalid, or placeholder values produce status 1. Human and JSON output
contain destination paths and missing key names only; `.env` and process
environment values are never emitted.

## validate

Validate scenario YAML, locator YAML, runtime config, evidence policy, and
review metadata.

Responsibilities:

- Validate schema and `apiVersion`.
- Reject inline secrets.
- Reject unreviewed mutating locators for reviewed scenarios.
- Reject destructive or unrecoverable MVP actions.
- Require cleanup or final-state assertions for write scenarios.
- Validate bridge locator page scope.
- Validate `runtime-config.evidence.logs` shape when live log feedback is
  configured.

Runtime log feedback is configured in runtime config, not discovered by
guessing project files:

```yaml
evidence:
  mode: redacted-summary
  logs:
    tailLines: 200
    rootEnv: RVR_V3_CLIENT_LOG_ROOT
    sources:
      - name: app
        pathEnv: RVR_V3_APP_LOG_PATH
      - name: rotated-app
        globEnv: RVR_V3_APP_LOG_GLOB
      - name: bridge
        bridge: true
```

`rootEnv` reads the client log root directory from the loaded runtime `envFile`
or process environment. Without `root` or `rootEnv`, log paths default to
`--automation-root`. `pathEnv` and `globEnv` read source paths relative to the
configured log root. Fixed `root`, `path`, and `glob` values are also allowed
for stable local layouts. Each source must define exactly one of `path`,
`pathEnv`, `glob`, `globEnv`, or `bridge`. File and glob sources read client
logs; `bridge: true` calls the live bridge `rvr.logs` command. The runner
writes only redacted log tails to sanitized evidence. A glob with no matches
is treated as an empty rotated-log source. Collection is bounded to 100 files
per glob and the final 1 MiB of each file before applying `tailLines`.

## Backend Selection

`observe`, `act`, and `run` select exactly one backend per invocation:

```text
--fixture <bridge-fixture-json>
--bridge-url ws://127.0.0.1:<port> --token-env <ENV_NAME> --bridge-session-id <id> --window-binding <binding>
```

`--fixture` and `--bridge-url` are mutually exclusive. Fixture mode is the fast
deterministic authoring and CI lane and always writes `releaseReady: false`.
Live bridge mode connects through the token-protected loopback bridge and is
the only runner proof mode that may write `releaseReady: true`.

## Starting and stopping a live client

The runner does not launch the Qt client. Live validation must use a Debug or
test build compiled with `RVR_V3_TEST_BRIDGE_ENABLED`; release builds must not
expose the bridge. Complete every launch, listener check, observe, and live run
in one controlled PowerShell session. Do not start a client from a short-lived
shell and invoke the runner elsewhere: the process can be reclaimed and the two
commands can resolve different ports.

`RVR_V3_BRIDGE_PORT` belongs in consumer `.env` and is optional. Use `28967`
when it is absent or empty. A non-numeric value or a value outside `1..65535`
is a fail-fast configuration error. Use the resulting parsed port both when
starting the client and when building the runner `--bridge-url`; never copy a
second literal port into the run command. From the repository root, replace the
marked paths and stable identifiers, then execute this whole block as one unit:

```powershell
$automationRoot = Join-Path $PWD 'runtime-validation'
$rvrScript = '<path-to-runtime-validation-runner-v3>\scripts\rvr_v3.py'
$clientPath = Join-Path $PWD 'out/build/ninja-debug/bin/UnifiedClientPro.exe'
$clientWorkingDirectory = Split-Path -Parent $clientPath
$scenarioPath = Join-Path $automationRoot 'scenarios/<reviewed-scenario>.yaml'
$locatorPath = Join-Path $automationRoot 'locators/<reviewed-locators>.yaml'
$outputDir = Join-Path $automationRoot 'build/rvr-v3/live-session'
$bridgeSessionId = 'rvr-v3-session'
$windowBinding = 'main-window'
$tokenEnv = '<bridge.tokenEnv from config/runtime.yaml>'
$managedEnvNames = @($tokenEnv, 'RVR_V3_BRIDGE_PORT', 'RVR_V3_BRIDGE_SESSION_ID')
$priorEnv = @{}
$client = $null

try {
  if (-not (Test-Path -LiteralPath $rvrScript -PathType Leaf)) { throw 'RVR v3 runner script was not found.' }
  if (-not (Test-Path -LiteralPath $clientPath -PathType Leaf)) { throw 'Requested Debug/test client executable was not found.' }
  $envPath = Join-Path $automationRoot '.env'
  if (-not (Test-Path -LiteralPath $envPath -PathType Leaf)) { throw 'Consumer .env was not found.' }

  # Read only key/value records; never echo local values or evaluate .env as PowerShell.
  $envValues = @{}
  foreach ($rawLine in [System.IO.File]::ReadLines($envPath)) {
    $line = $rawLine.Trim()
    if ([string]::IsNullOrWhiteSpace($line) -or $line.StartsWith('#')) { continue }
    $separator = $line.IndexOf('=')
    if ($separator -gt 0) {
      $envValues[$line.Substring(0, $separator).Trim()] = $line.Substring($separator + 1).Trim()
    }
  }
  if ([string]::IsNullOrWhiteSpace($tokenEnv) -or $tokenEnv -match '^<.*>$') { throw 'Set $tokenEnv to bridge.tokenEnv from config/runtime.yaml.' }
  $token = $envValues[$tokenEnv]
  if ([string]::IsNullOrWhiteSpace($token)) { throw 'Configured bridge token environment is absent or empty in consumer .env.' }
  $portText = if ($envValues.ContainsKey('RVR_V3_BRIDGE_PORT') -and -not [string]::IsNullOrWhiteSpace($envValues['RVR_V3_BRIDGE_PORT'])) { $envValues['RVR_V3_BRIDGE_PORT'] } else { '28967' }
  [int]$bridgePort = 0
  if (-not [int]::TryParse($portText, [ref]$bridgePort) -or $bridgePort -lt 1 -or $bridgePort -gt 65535) {
    throw 'RVR_V3_BRIDGE_PORT must be an integer from 1 through 65535.'
  }
  $bridgeUrl = "ws://127.0.0.1:$bridgePort"

  foreach ($name in $managedEnvNames) { $priorEnv[$name] = [Environment]::GetEnvironmentVariable($name, 'Process') }
  Set-Item -LiteralPath "Env:$tokenEnv" -Value $token
  Set-Item -LiteralPath 'Env:RVR_V3_BRIDGE_PORT' -Value $bridgePort
  Set-Item -LiteralPath 'Env:RVR_V3_BRIDGE_SESSION_ID' -Value $bridgeSessionId
  & python $rvrScript config --automation-root $automationRoot --runtime-config config/runtime.yaml --json
  if ($LASTEXITCODE -ne 0) { throw 'RVR runtime configuration preflight failed.' }

  $expectedClientPath = [System.IO.Path]::GetFullPath($clientPath)
  $client = Start-Process -FilePath $expectedClientPath -WorkingDirectory $clientWorkingDirectory -WindowStyle Normal -PassThru
  $deadline = [DateTime]::UtcNow.AddSeconds(30)
  do {
    $listener = Get-NetTCPConnection -State Listen -LocalPort $bridgePort -ErrorAction SilentlyContinue |
      Where-Object { $_.OwningProcess -eq $client.Id -and $_.LocalAddress -in @('127.0.0.1', '::1') } |
      Select-Object -First 1
    if ($listener) { break }
    Start-Sleep -Milliseconds 250
  } while ([DateTime]::UtcNow -lt $deadline)
  if (-not $listener) { throw 'The started client did not expose the expected loopback bridge listener in time.' }

  # Observe is read-only and must pass before the scenario can mutate client state.
  & python $rvrScript observe --automation-root $automationRoot --output-dir $outputDir --bridge-url $bridgeUrl --token-env $tokenEnv --bridge-session-id $bridgeSessionId --window-binding $windowBinding --json
  if ($LASTEXITCODE -ne 0) { throw 'Read-only bridge observe failed; live scenario was not started.' }
  & python $rvrScript run --automation-root $automationRoot --scenario $scenarioPath --locators $locatorPath --runtime-config config/runtime.yaml --bridge-url $bridgeUrl --token-env $tokenEnv --bridge-session-id $bridgeSessionId --window-binding $windowBinding --proof-mode live --output-dir $outputDir --json
  if ($LASTEXITCODE -ne 0) { throw 'Live scenario failed; inspect the runner evidence and diagnosis artifacts.' }
}
finally {
  # Only close the exact process started above after validating both PID and executable path.
  if ($client -and (Get-Process -Id $client.Id -ErrorAction SilentlyContinue)) {
    $runningClient = Get-Process -Id $client.Id -ErrorAction SilentlyContinue
    if ($runningClient -and [System.IO.Path]::GetFullPath($runningClient.Path) -eq $expectedClientPath) {
      Stop-Process -Id $client.Id -Force
    }
  }
  foreach ($name in $managedEnvNames) {
    if ($null -eq $priorEnv[$name]) { Remove-Item -LiteralPath "Env:$name" -ErrorAction SilentlyContinue }
    else { Set-Item -LiteralPath "Env:$name" -Value $priorEnv[$name] }
  }
}
```

For unattended execution use `-WindowStyle Hidden`. Keep the token in the
process environment only; never echo it or pass it on the command line. If the
bridge cannot connect, mark live validation blocked and preserve the failure
result; do not use desktop-wide input or guess a locator.

If canonical reviewed scenario/locator files already exist, reuse them. The
login smoke scenario is an existing canonical path; verify its live result,
not re-author or re-solidify it.

For `run`, live bridge options may be preconfigured in runtime config:

```yaml
envFile: .env
bridge:
  url: ws://127.0.0.1:28967
  tokenEnv: RVR_V3_BRIDGE_TOKEN
  bridgeSessionId: <bridge-session-id>
  windowBinding: <window-binding>
```

When `envFile` is set and the file exists, the runner loads it before resolving
`secretRef` values or the bridge token. Existing process environment variables
take precedence over values loaded from the file.

## observe

Connect to the selected backend and print the current reduced state.

Responsibilities:

- Authenticate to the local WebSocket + JSON-RPC bridge.
- Call `state` and optionally `tree`.
- Write a local observation artifact.
- Redact restricted values.

## act

Execute one allowlisted action against the bridge.

Responsibilities:

- Resolve exactly one target, except for targetless `keyChord`.
- Check page, visibility, enabled state, bounds, and action allowlist.
- Execute the action.
- Verify the declared postcondition.
- Write a single-step trace.
- In live bridge mode, collect redacted app log/API feedback when configured and
  include it in the action evidence.

`act` is the debugging surface for the observe-plan-act loop. It should not run
multi-step scenarios.

Supported actions are `click`, `rightClick`, `doubleClick`, `drag`, `toggle`,
`focus`, `type`, `select`, `wait`, and live-only `keyChord`. `keyChord` is a
targetless direct action that requires `--key <canonical-key>` and accepts
repeatable `--modifier <Ctrl|Alt|Shift|Meta>` options. It sends an in-process
Qt key event only to the bridge-bound window; it still requires `--locators`
and `--postcondition` so the resulting business state is verified. `type` and
`select` require value input
through `--value`; `type` may use `--secret-ref <NAME>` with `--runtime-config`
so the runner resolves the value from the configured environment secret while
traces record only the `secretRef` and redacted marker. `drag` requires finite
`--delta-x` and `--delta-y` values with at least one non-zero component. `wait`
is read-only condition polling and requires `--postcondition <json-file>`;
`--postcondition` accepts a JSON file path, not inline JSON. The scenario-only
`ensure` control-flow action is rejected by `act`.

`keyChord` is rejected in fixture mode, when `--key` is missing or padded,
when modifiers are unknown or repeated, and when the bridge response lacks the
expected session/window binding evidence. Bridge-side canonical key validation
remains authoritative for the consuming Qt application.

Live `act` accepts `--runtime-config` for every supported action so configured
redacted log and bridge feedback can be collected. `--value` and
`--secret-ref` remain limited to `type`/`select` value input as described above.

## bootstrap-locators

Generate a fixture-backed locator candidate catalog from the current bridge
tree. The future live backend should expose the same reduced tree shape; fixture
mode is enough for deterministic CI today.

Responsibilities:

- Read current fixture or live tree through the runner backend.
- Extract stable `testId`, `objectName`, `page`, and `role` candidates from
  visible current-page elements.
- Write `generated-locator-candidates.yaml`.
- Mark every candidate `review.state: generated`.
- Fail before writing artifacts when visible candidates duplicate the same
  stable identity.
- Never promote candidates to `reviewed`.
- Avoid raw restricted evidence and secret values in generated artifacts.

Command shape:

```text
python scripts/rvr_v3.py bootstrap-locators --automation-root <root> --fixture <bridge-fixture-json> --output-dir generated [--json]
```

## author

Run a natural-language goal through a deterministic SubAgent JSONL adapter.

Responsibilities:

- Observe current fixture state through the runner.
- Accept either an existing locator catalog with `--locators` or generated
  locator candidates with `--bootstrap-locators`.
- When bootstrap mode is used, create `generated-locator-candidates.yaml` first
  and use it for exploration.
- Send only sanitized observations and trace summaries to `scenario-explorer`.
- Validate every SubAgent JSON object with the contract layer.
- Execute `act`, `observe`, and `export` command plans through runner/export gates.
- Treat natural-language goals as incomplete descriptions. The author loop must
  observe the current state, handle known intermediate branches, execute one
  bounded action, inspect bridge plus log/API feedback, and then decide the next
  step or stop as blocked.
- After export, request `safety-reviewer`, write a hash-bound
  `safety-review-report.json`, then run `prove-locators` against the generated
  scenario and locator drafts with the same fixture only when safety status is
  `passed`.
- Return `proofPath` for the generated fixture uniqueness proof.
- Report a consolidation decision after authoring. When the trace succeeded,
  safety review passed, and locator uniqueness proof exists, return a recommendation to solidify the path with `rvr-v3 review` and include the
  generated scenario, locators, trace, safety report, and proof paths. When any gate is missing or failed, return the blocking reasons instead of silently continuing exploration.
- If safety review fails, stop and write a diagnosis-ready safety failure
  artifact instead of continuing to uniqueness proof or review.
- If proof generation fails, stop and write a diagnosis-ready uniqueness
  failure artifact instead of continuing toward review or run.
- Stop without generated artifacts on blocked or malformed SubAgent output.
- Write a sanitized workflow transcript and export-compatible `ActionTrace`.

Command shape:

```text
python scripts/rvr_v3.py author --automation-root <root> --goal "<natural language goal>" (--locators <locators-yaml> | --bootstrap-locators) --runtime-config <runtime-config-yaml> --fixture <bridge-fixture-json> --output-dir <output-dir> [--generated-output-dir <dir>] --subagent-script <jsonl> [--max-iterations <n>] [--json]
```

`--subagent-script` is a deterministic JSONL adapter for tests and fixture CI.
It does not call a real LLM. For static fixture scripts, the safety reviewer
entry may use `__RVR_V3_TRACE_HASH__`, `__RVR_V3_SCENARIO_HASH__`, and
`__RVR_V3_LOCATOR_HASH__` placeholders; the adapter binds them from the current
exported artifacts in the safety-reviewer request.

Bootstrap-created locator candidates are generated draft material. Author still
requires `safety-reviewer`, `prove-locators`, and `review` before any locator
becomes reviewed.

## explore

Run a deterministic fixture smoke for the legacy one-step planner.

Responsibilities:

- Observe current state.
- Resolve one built-in fixture plan for the supplied goal.
- Execute through the runner safety gates.
- Observe again and verify.
- Stop on ambiguity, policy violation, failed postcondition, or completion.
- Write a full action trace.

`author` is the primary natural-language SubAgent workflow. `explore` remains a
fixture smoke/debugging surface until it delegates to the same workflow.
Exploration output is generated draft material, not reviewed CI truth.

## run

Run a reviewed scenario against fixture or live proof.

Responsibilities:

- Load scenario, locators, and runtime config.
- Validate before execution.
- Execute step-by-step through the bridge.
- Support declarative `wait` steps that poll a scenario target and allowlisted
  property before the next action. A wait step does not pre-resolve the target,
  so it can wait for a child control that appears after a preceding action.
- For live bridge proof, poll through short `rvr.property` requests rather
  than a single blocking bridge wait request. This returns control to the Qt
  GUI event loop between polls while retaining the runner's 15-second wait
  bound and the first matching observation as the postcondition evidence.
- A live `visible: false` condition treats an absent target as not visible;
  missing targets remain unresolved for every other property or expected value.
- A wait condition or postcondition may declare an integer `timeoutMs` from
  `1` to `30000` when a documented external boundary, such as first-frame
  rendering, requires a condition-specific budget. This does not change the
  default 15-second bound for other conditions.
- Support constrained `ensure` steps for idempotent toggle-style navigation:
  the runner skips an already-satisfied condition, or performs the declared
  `whenFalse` click and verifies the condition as its postcondition.
- Record result JSON, action trace, and evidence.
- For live proof, record the bridge state/tree, action result, redacted log
  tail, and relevant API outcome for each mutating step when available.
- Store live step feedback under `sanitized/live-feedback/` and reference it
  from the action trace via `evidencePaths`.
- Run cleanup or final-state assertions for write scenarios.
- Write `releaseReady: false` for fixture proof.
- Write `releaseReady: true` only for passed live proof bound to the current
  scenario and locator hashes.

Command shapes:

```text
python scripts/rvr_v3.py run --automation-root <root> --scenario <reviewed-scenario-yaml> --locators <reviewed-locators-yaml> --runtime-config <runtime-config-yaml> --fixture <bridge-fixture-json> --output-dir <output-dir>
python scripts/rvr_v3.py run --automation-root <root> --scenario <reviewed-scenario-yaml> --locators <reviewed-locators-yaml> --runtime-config <runtime-config-yaml> --bridge-url ws://127.0.0.1:<port> --token-env <ENV_NAME> --bridge-session-id <id> --window-binding <binding> --proof-mode live --output-dir <output-dir>
python scripts/rvr_v3.py run --automation-root <root> --scenario <reviewed-scenario-yaml> --locators <reviewed-locators-yaml> --runtime-config <runtime-config-yaml> --proof-mode live --output-dir <output-dir>
```

## export

Convert a successful exploration trace into deterministic YAML drafts.

Responsibilities:

- Generate scenario YAML.
- Generate locator YAML suggestions.
- Preserve action reasons and postconditions.
- Mark generated artifacts as `generated`, not `reviewed`.
- Reference restricted evidence without copying raw content into committed
  files.

## prove-locators

Generate a fixture uniqueness proof for the targets a scenario actually uses.

Responsibilities:

- Load the current scenario, locators, and bridge fixture.
- Resolve every scenario-referenced target through `locators[target].bridge`.
- Count structural candidates in the fixture current-page scope, including
  targets currently hidden when the scenario asserts `visible: false`.
- Fail before writing proof artifacts when a required target is missing or
  ambiguous.
- Write `uniqueness-proof.json` with current scenario and locator hashes.

Command shape:

```text
python scripts/rvr_v3.py prove-locators --automation-root <root> --scenario <scenario-yaml> --locators <locators-yaml> --fixture <bridge-fixture-json> --output-dir <output-dir> [--json]
```

Fixture proof is deterministic CI evidence. Live proof is reserved for the
future live bridge backend.

## safety-review

Validate and write a `safety-reviewer` report artifact before deterministic
promotion.

Responsibilities:

- Read the SubAgent report JSON from `--subagent-report`.
- Validate it against the `safety-reviewer` SubAgent contract.
- Verify `traceHash`, `scenarioHash`, and `locatorHash` against the current
  trace, generated scenario, and generated locators.
- Write `safety-review-report.json` to the requested output directory.
- Preserve failed reports as artifacts while leaving review promotion blocked.

Command shape:

```text
python scripts/rvr_v3.py safety-review --automation-root <root> --scenario <generated-scenario-yaml> --locators <generated-locators-yaml> --trace <trace-json> --subagent-report <safety-report-json> --output-dir <output-dir> [--json]
```

## diagnose

Validate and write a `failure-diagnoser` artifact after a runner or author gate
fails.

Responsibilities:

- Read sanitized failure context from `--failure-context`.
- Read the SubAgent diagnosis JSON from `--subagent-report`.
- Validate it against the `failure-diagnoser` SubAgent contract.
- Write `failure-diagnosis.json` to the requested output directory.
- Preserve failed command, sanitized error, evidence paths, `safeToRerun`, and
  any safe recommended command.
- Never execute `recommendedCommand`; diagnosis is advisory only.
- Reject `recommendedCommand: act`.

Command shape:

```text
python scripts/rvr_v3.py diagnose --automation-root <root> --failure-context <failure-context-json> --subagent-report <diagnosis-json> --output-dir <output-dir> [--json]
```

## review

Promote generated scenario and locator artifacts to reviewed state after both
semantic and deterministic gates pass.

Responsibilities:

- Require a safety-reviewer report with no blocking findings.
- Require a successful trace from `explore` or `run`.
- Require a `prove-locators` uniqueness proof bound to the current scenario and
  locator documents.
- Require fixture or live bridge proof that every reviewed locator resolves
  uniquely in its declared page scope.
- Validate schema and review metadata.
- Reject inline secrets.
- Verify generated trace provenance.
- Require postconditions for every mutating action.
- Require cleanup or final-state assertions for write scenarios.
- Verify bridge locator page scope.
- Prefer reviewed action locators that include `testId`, `role`, and `page`;
  reject or diagnose ambiguous duplicate-`testId` locators instead of silently
  choosing one target.
- Verify locator uniqueness against fixture or live bridge evidence.
- Write `review.state: reviewed`, `reviewer`, and `reviewedAt`.

`review` is the only command that may promote generated artifacts to reviewed
state. Manual YAML edits to `review.state` should fail validation unless the
expected review metadata and deterministic evidence are present.

`review` updates the supplied scenario and locator files in place; it does not
move them into consumer-owned canonical directories. After a successful review,
the operator must place the reviewed scenario in `scenarios/`, the reviewed
locator set in `locators/`, and—when required by the consumer repository's
existing policy—the exact sanitized successful review trace in `traces/`.
Generated authoring files alone are not a complete consumer solidification.

## Common Options

Expected common options:

```text
--automation-root <path>
--bridge-url ws://127.0.0.1:<port>
--token-env <ENV_NAME>
--bridge-session-id <id>
--window-binding <binding>
--scenario <path>
--locators <path>
--runtime-config <path>
--output-dir <path>
--fixture <path>
--json
```

Fixture mode is required for authoring and deterministic CI.

`--automation-root` points to the consuming application's
`runtime-validation/` directory, not to the v3 runner directory.

Fixture-reviewed scenarios may run in fixture CI and produce non-release-ready
proof. Release or live acceptance requires a successful live Qt run record for
the same reviewed scenario and locator hashes.

`run --allow-generated-fixture` is limited to fixture mode. It creates a
non-release-ready trace for a generated scenario before `review`; it never
permits a generated scenario to use the live bridge.
