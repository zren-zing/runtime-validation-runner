# Client Automation Testing Execution Boundaries

This reference captures the stable operating boundaries for
`client-automation-testing` and is intended for repeated skill use.

## Supported Lanes

- `uia` is the primary interactive lane.
- `vision` is a proof-only fallback lane for visual waits and assertions.
- No other automation lane is allowed.

## Interaction Rules

- Use UIA first for click, fill, invoke, drag, type, wait, and read actions.
- Try UIA pattern execution and target-window message execution before any real
  external mouse or keyboard input.
- Do not use UIA wrapper mouse helpers as a "safe" shortcut.
- Physical input is outside this skill's execution path. Treat any physical
  input requirement as a coverage gap for mapper or application repair.

## Vision Rules

- Vision may be used only for target-window screenshots, visual waits, and
  visible-proof assertions.
- Vision must not click, fill, invoke, drag, type, or read hidden UI state.
- Vision fallback must be explicitly declared and backed by reviewed locator
  metadata.

## Evidence Boundary

- Scope screenshots, OCR sources, crops, and matches to the bound application
  window.
- Never capture the full desktop or unrelated windows.
- Do not write secrets, runtime config values, OCR text, screenshots, or raw
  evidence to stdout or committed files.

## Mapper Handoff

- Use mapper when business-domain selection is ambiguous.
- Use mapper when UIA coverage is missing, weak, or interactive input would be
  required.
- Use mapper feedback flow for locator/state/assertion gaps discovered during
  live runs.
