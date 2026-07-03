# Client Automation Mapper Map Review Readiness Checklist

Use this checklist before promoting generated mapper output for review.

## Candidate Quality

- Capture mode is explicit: single prepared state (`discover-uia`) or
  operator-guided multi-state session (`capture-session`).
- Single-state discovery is not presented as full application coverage.
- UIA candidates are unique or explicitly disambiguated.
- Vision candidates are region-scoped and variant-aware when needed.
- Generated business-domain inference includes confidence and review questions.
- Business-domain inference comes from captured or reviewed map metadata rather
  than hard-coded application-specific guesses.

## Review Safety

- No reviewed locator is being deleted or silently weakened.
- No reviewed UIA locator is being replaced with vision fallback.
- Generated output stays reviewable and does not self-promote to reviewed.

## Evidence Hygiene

- Evidence is scoped to the selected application window.
- Restricted artifacts are not being committed.
- Raw OCR text and raw screenshots are retained only in explicit debug flows.
