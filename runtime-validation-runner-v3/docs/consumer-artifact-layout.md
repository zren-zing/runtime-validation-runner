# Consumer Artifact Layout

Status: Draft
Date: 2026-07-06

## Purpose

This document defines where application-specific v3 artifacts live.

`runtime-validation-runner-v3` is the reusable runner and design surface. The
tested Qt application owns its scenarios, locators, fixtures, runtime config,
review metadata, and local evidence.

## Layout

Recommended consumer-owned layout:

```text
runtime-validation/
  .env                         # local, never tracked
  scenarios/
    login-smoke.yaml
    search-record.yaml
  locators/
    pages.yaml
    controls.yaml
  fixtures/
    bridge-tree-login.json
    bridge-tree-home.json
  config/
    runtime.yaml               # local actual config
    runtime.example.yaml
    runtime.env.example
  traces/
    .gitkeep
  evidence/
    .gitignore
  README.md
```

## Tracked Files

Track:

- `scenarios/*.yaml`
- `locators/*.yaml`
- sanitized deterministic `fixtures/*.json`
- `config/runtime.example.yaml`
- `config/runtime.env.example`
- local README or ownership notes

Do not track:

- real runtime config with credentials
- local `.env` files containing bridge tokens, usernames, or passwords
- raw screenshots
- raw bridge tree dumps from real users
- logs with local paths or business data
- generated traces unless explicitly sanitized
- restricted evidence

## Review promotion and canonical storage

The `review` command changes the supplied scenario and locator files in place.
It writes reviewed metadata but does not relocate files from `generated/` into
the consumer's canonical directories. After the review gate passes:

- store the reviewed scenario in `scenarios/`;
- store the matching reviewed locator set in `locators/`;
- when the repository already tracks sanitized per-scenario review traces,
  store the exact successful trace referenced by `reviewStamp.traceHash` in
  `traces/`;
- keep live run results, feedback bundles, failure diagnoses, raw logs, and
  restricted evidence in ignored build or evidence directories.

`scenarios/` and `locators/` are canonical CI inputs. `generated/` is an
authoring/export workspace and must not be the only location of a path reported
as solidified. A fixture-reviewed canonical scenario may be tracked with
`releaseReady: false`; release readiness still requires a matching successful
live run.

## First-use configuration

The skill performs a runtime configuration preflight before secret-backed or
live work. It uses `config/runtime.example.yaml` and
`config/runtime.env.example` as the discoverable parameter inventory. When
actual files do not exist, materialize them without overwriting existing files:

```powershell
python scripts/rvr_v3.py config --automation-root <root> --init
```

Check readiness without changing files:

```powershell
python scripts/rvr_v3.py config --automation-root <root> --runtime-config config/runtime.yaml --json
```

The preflight reports only missing key names and their destination file. It
must never print `.env` values or ask for tokens and passwords in chat. Fill
those values directly in `runtime-validation/.env`, or inject the same keys
through CI or a secret manager. The actual files are reused on later runs, so
setup is repeated only when a newly required key is missing.

Runtime config may declare live log evidence sources under
`evidence.logs.sources`. Keep committed examples generic, and keep real local
paths, machine-specific globs, and raw log files out of version control. During
live proof the runner resolves configured `pathEnv`, `globEnv`, `path`, and
`glob` sources relative to `evidence.logs.root`, `evidence.logs.rootEnv`, or
`--automation-root` when no log root is configured. It can also call the bridge
`rvr.logs` command for sources marked `bridge: true`. Prefer `rootEnv` with
`pathEnv` and `globEnv` when the client log location differs by machine.

Runtime config may also point at a local env file:

```yaml
envFile: .env
secrets:
  username:
    env: RVR_V3_USERNAME
  password:
    env: RVR_V3_PASSWORD
```

The env file lives under `--automation-root` and contains the local values:

```text
RVR_V3_USERNAME=test-user@example.com
RVR_V3_PASSWORD=test-password
RVR_V3_BRIDGE_TOKEN=<bridge-token>
RVR_V3_CLIENT_LOG_ROOT=C:\Users\me\AppData\Local\YourApp\logs
RVR_V3_APP_LOG_PATH=app.log
RVR_V3_APP_LOG_GLOB=app-*.log
```

Keep only an `.env.example` style file in version control. The real `.env`
file is local or supplied by CI secrets.

## Runner Usage

The runner uses the consumer directory as `--automation-root`:

```powershell
python runtime-validation-runner-v3/scripts/rvr_v3.py validate `
  --automation-root path/to/qt-app/runtime-validation
```

V3 runner code and consumer artifacts stay separate. A consumer may copy starter
templates later for reference, but the author workflow can generate draft
scenario and locator artifacts directly under the tested application's
`runtime-validation/` tree.

## Templates

The v3 runner may provide starter templates under
`runtime-validation-runner-v3/templates/`. These templates are examples only.
Consumers do not need to copy them before using
`python scripts/rvr_v3.py author`; bootstrap mode can start from the current
bridge fixture or live tree, write generated drafts, and then promote only
through the review gate. Copy templates only when a team intentionally wants a
static reference file.
