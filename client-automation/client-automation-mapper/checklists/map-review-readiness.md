# Client Automation Mapper Map Review Readiness Checklist

Use this checklist before promoting generated mapper output for review.

## Candidate Quality

- Capture mode is explicit: single prepared state (`discover-uia`) or
  operator-guided multi-state session (`capture-session`).
- Single-state discovery is not presented as full application coverage.
- UIA candidates are unique or explicitly disambiguated.
- Vision candidates are region-scoped and variant-aware when needed.
- Pointer fallback candidates are tied to reviewed vision recognition, not raw
  coordinates or full-desktop screenshots.
- Fallback candidates include UIA remediation requirements for each
  target/action: `AutomationId`, `ControlType`, `Name`, enabled state, visible
  state, bounds, and required patterns.
- Generated business-domain inference includes confidence and review questions.
- Business-domain inference comes from captured or reviewed map metadata rather
  than hard-coded application-specific guesses.

## Review Safety

- No reviewed locator is being deleted or silently weakened.
- No reviewed UIA locator is being replaced with vision fallback.
- No pointer fallback is being added, promoted, or used silently.
- Pointer fallback is reviewed or CI-approved before use.
- Pointer fallback is target-window scoped, has a unique reviewed vision match,
  meets minimum confidence, recaptures before action, verifies a postcondition,
  and fails closed on any unmet condition.
- Generated output stays reviewable and does not self-promote to reviewed.

## Evidence Hygiene

- Evidence is scoped to the selected application window.
- Restricted artifacts are not being committed.
- Raw OCR text and raw screenshots are retained only in explicit debug flows.
- Pointer fallback does not rely on stale evidence, unbound windows, active
  screens, full-desktop captures, or multiple visual matches.
