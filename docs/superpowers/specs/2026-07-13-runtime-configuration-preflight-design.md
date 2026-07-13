# Runtime Configuration Preflight Design

Date: 2026-07-13
Status: Approved

## Goal

Provide an executable configuration discovery, materialization, and preflight
mechanism for Runtime Validation Runner v3. A consumer configures bridge,
account, password, and external client log values once, while every live
mutation is blocked until the values required by that operation are ready.

## Scope

This design adds one CLI command, one shared preflight module, and enforcement
at existing execution boundaries. It does not add generic runtime parameters,
`paramRef`, a secret manager, or any SubAgent contract fields.

## CLI Interaction

Add `config` to the existing flat command inventory.

```powershell
python scripts/rvr_v3.py config `
  --automation-root <runtime-validation-root> `
  --init

python scripts/rvr_v3.py config `
  --automation-root <runtime-validation-root> `
  --runtime-config config/runtime.yaml `
  --json
```

`config --init` performs idempotent first-use materialization:

1. Create `<automation-root>/config/` when absent.
2. Copy bundled `templates/runtime.example.yaml` to
   `config/runtime.example.yaml` when absent.
3. Copy bundled `templates/runtime.env.example` to
   `config/runtime.env.example` when absent.
4. Copy the consumer runtime example to `config/runtime.yaml` when absent.
5. Copy the consumer env example to `<automation-root>/.env` when absent.
6. Add `.env` and `config/runtime.yaml` to the consumer root `.gitignore`
   when those entries are absent.

Existing files are never overwritten. Initialization returns success when the
filesystem operations succeed, even when placeholders remain. Its response
contains `created`, `existing`, `files`, `missing`, and `ready`, but never
contains a configuration value.

`config` without `--init` is read-only. It returns success only when the
checked inventory is ready. Missing, empty, malformed, or placeholder values
produce a nonzero status and report only destination paths and key names.

## Fixed Files

The executable behavior uses the paths already defined by the skill:

- `<automation-root>/config/runtime.yaml`
- `<automation-root>/.env`
- `<automation-root>/config/runtime.example.yaml`
- `<automation-root>/config/runtime.env.example`

Bundled `templates/runtime.example.yaml` and
`templates/runtime.env.example` remain the canonical field inventory.

## Preflight Module

Create a focused `rvr_v3.runtime_config_preflight` module. It owns:

- canonical template discovery relative to the installed v3 package;
- non-overwriting file materialization;
- `.gitignore` entry management;
- `.env` parsing without printing or returning values;
- placeholder detection;
- required-key discovery;
- sanitized status payloads and a typed preflight error.

The status payload contains key names and paths only. Secret or local values
must not appear in return objects, exceptions, stdout, traces, evidence, or
SubAgent input.

## Required-Key Discovery

Standalone `config` checks the known inventory exposed by the runtime and env
examples. Operation-specific enforcement checks only what the operation uses:

- live bridge: effective URL, token environment name and value, bridge session
  id, and window binding;
- scenario execution: every `secretRef` used by steps or cleanup;
- configured file logs: `rootEnv`, `pathEnv`, and `globEnv` names and values;
- bridge log sources: no additional environment value beyond the live bridge
  requirements.

CLI bridge arguments continue to override runtime config defaults. Effective
override values participate in preflight, preserving existing CLI behavior.

A value is missing when it is absent, empty after trimming, or a template
placeholder such as `<bridge-session-id>`. Environment variable names are
validated before lookup.

## Execution Boundaries

Live `run` performs preflight after loading and validating scenario, locator,
runtime YAML, and local env values, but before constructing `BridgeBackend`.
Therefore no bridge connection, find, click, type, select, toggle, cleanup, or
evidence write occurs when configuration is incomplete.

Live `act --secret-ref` validates its referenced environment value before
constructing the backend or dispatching the action. Fixture `act` retains its
existing behavior while still rejecting missing or placeholder secret values.

`author` validates that the runtime config document exists and is structurally
valid. Fixture authoring does not require live-only values, because it must
remain usable without a live bridge. The skill invokes `config --init` for
first-use materialization before authoring when the fixed files are absent.

## Errors And Output

Human output is grouped by destination file and lists missing key names only.
JSON output follows the existing command envelope and includes sanitized
fields such as:

```json
{
  "ok": false,
  "command": "config",
  "ready": false,
  "files": {
    "runtimeConfig": "config/runtime.yaml",
    "envFile": ".env"
  },
  "missing": {
    "runtimeConfig": ["bridge.bridgeSessionId"],
    "env": ["RVR_V3_PASSWORD"]
  }
}
```

No error includes the missing value, an absolute local log path, or the full
contents of `.env`.

## Tests

Tests follow red-green-refactor and cover:

- `config --init` creates all four files and ignore entries;
- initialization is idempotent and never overwrites edits;
- status output lists keys and paths but not values;
- placeholders, empty values, and missing environment variables are detected;
- process environment values override `.env` values;
- live `run` fails before the fake bridge receives any request;
- live `act --secret-ref` fails before dispatch;
- CLI overrides satisfy effective live bridge requirements;
- fixture authoring does not require live-only values;
- command inventory and runner documentation stay synchronized.

The packaging validation and complete existing pytest suite remain required
before completion.

## Security Boundaries

The runtime config and `.env` are trusted local operator inputs. Log paths are
still constrained by the separately configured external client log root.
Preflight adds no arbitrary file discovery and does not weaken loopback,
session, window-binding, token, release-build, or evidence-redaction gates.
