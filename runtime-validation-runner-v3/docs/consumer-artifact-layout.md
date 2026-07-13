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
    runtime.example.yaml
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
