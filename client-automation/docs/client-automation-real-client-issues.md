# Client Automation Real-Client Issue Log

Status: Draft
Date: 2026-07-02

This log records issues exposed during real-client smoke testing of the
`client-automation-testing` and `client-automation-mapper` skills. It is
application-neutral and intentionally omits product names, executable paths,
window titles, tenant names, and consumer-specific business terms.

## Scope

The real-client smoke covered this workflow shape:

1. Attach to an already-running desktop client.
2. Use mapper to capture current UI states while a user manually navigates.
3. Use testing to execute a reviewed business scenario against the captured
   map.
4. Feed live execution gaps back into mapper for map repair.

The current strategy remains UIA-first with target-window vision recognition as
proof-only fallback. Bridge drivers, hidden protocols, source scanning, and
full-desktop capture remain out of scope.

## Issue Summary

| ID | Issue | Current status | Evidence / owner |
| --- | --- | --- | --- |
| RC-001 | Testing initially had fixture-style validation but no practical live client execution path. | Partially resolved | Live mode, UIA driver, result envelopes, and feedback output exist. Full real-client scenario success still depends on reviewed maps and UIA exposure. Owner: testing. |
| RC-002 | When execution path was unclear, testing inferred actions instead of asking or producing ordered uncertainty. | Partially resolved | Skill now requires reviewed flows/locators first and coverage gaps when mutating path is unreliable. Remaining risk: richer interactive clarification flow is not implemented. Owner: testing + mapper. |
| RC-003 | User feedback from live failures did not automatically update mapper records. | Partially resolved | `run --live --feedback-output`, mapper `apply-feedback`, and `capture-state` exist. `apply-feedback` now preserves window binding, scenario step, status, severity, hints, and evidence context. Applying generated patches is still review-gated and not automatic. Owner: testing + mapper. |
| RC-004 | Mapper and testing were treated too independently, causing gaps between map generation, feedback, and execution. | Resolved in design and partially in code | Skill docs now describe feedback handoff, business-domain selection, mapper-reviewed metadata, coverage snapshot handoff, and `apply-feedback` vs `capture-state` triggers. Owner: both skills. |
| RC-005 | CAPTCHA or mandatory human verification can block full automation. | Open / policy-constrained | No solver is implemented. The current safe behavior is manual user completion or scenario segmentation. Owner: scenario author + application owner. |
| RC-006 | UIA tree sometimes did not change for context menus, dropdowns, or transient panels. | Partially resolved | Mapper `capture-session --capture-unchanged --capture-visual` records UIA unchanged plus visual-change signals. Remaining risk: automatic semantic classification of visually changed transient states is limited. Owner: mapper. |
| RC-007 | Context-menu actions such as right-click needed map support without relying on physical mouse. | Partially resolved | Testing routes `right_click` through UIA/window-message layer before reporting physical-input-required. Real OS/application coverage remains dependent on target controls. Owner: testing. |
| RC-008 | Testing operated the user's physical mouse/keyboard, interrupting current user work. | Resolved in policy and guarded in code | Skill states real physical input is never default. Live result records `physicalInput.used: false` and `required: true` instead of taking over devices. Owner: testing. |
| RC-009 | Vision screenshots or targets could accidentally use the whole desktop or active screen. | Partially resolved | Skill and design require target-window-only capture. Mapper visual discovery now rejects artifacts whose `windowBindingId` is missing or mismatched. Remaining risk: live testing still lacks a real target-window vision lane. Owner: mapper + testing. |
| RC-010 | Mapper had no clear way to know which UIA state belonged to which business area. | Partially resolved | `infer-business` combines UIA and target-window vision candidates into generated domain candidates and review questions using provided domain rules rather than hard-coded application terms. Remaining risk: confirmed business mapping merge into all map artifacts is still review-gated and minimal. Owner: mapper. |
| RC-011 | Manual intervention in mapper was too heavy; user wanted 鈥淯I ready, capture now鈥?rather than complex merge decisions. | Partially resolved | `capture-session --ready-confirm` lets the user only confirm readiness; mapper handles fingerprints and duplicate/changed signals. Remaining risk: automated naming and map merge quality still need review. Owner: mapper. |
| RC-012 | Source scanning was considered for action discovery but should be removed. | Resolved | Design remains UIA + vision only. No source-scanning implementation is part of mapper/testing. Owner: mapper. |
| RC-013 | Bridge/backdoor approach was considered risky and should be removed. | Resolved | Design and skill scope exclude bridge, hidden protocols, and hidden application endpoints. Owner: both skills. |
| RC-014 | Script files became too large and too flat. | Partially resolved | New layered packages exist under `scripts/mapper/*` and `scripts/testing/*`; core modules are mostly under 400 lines. CLI compatibility wrappers are still larger than ideal, especially mapper. Owner: both skills. |
| RC-015 | Live execution could false-pass by skipping navigation when the next target was already visible from stale state. | Resolved | Skip logic now requires the current navigation target and next target to be available before skipping. Owner: testing. |
| RC-016 | `run --business-domain` only rejected mismatched explicit scenarios and could not select by domain alone. | Resolved | `run` can select by business domain when exactly one scenario matches; multiple or zero matches fail closed. Owner: testing. |
| RC-017 | Live driver binding logic existed in two places and could drift. | Resolved | CLI wrapper delegates to `scripts/testing/execution/live.py` with injected compatibility hooks. Owner: testing. |
| RC-018 | Live testing declares UIA-first plus vision proof-only fallback, but `run --live` does not invoke a live vision lane. | Open | Fixture execution has vision fallback behavior, but live result currently reports no live fallbacks. This can still cause real-client coverage loss when UIA proof is unavailable. Owner: testing. |
| RC-019 | The shared `WindowBinding` contract is not enforced end-to-end in live testing. | Open | Live testing accepts a binding id but only binds through the current PID-oriented helper path. Mapper visual artifacts now validate `windowBindingId`, but testing live binding still needs full contract enforcement. Owner: testing. |
| RC-020 | Business-domain selection does not yet prove metadata was mapper-reviewed before testing uses it. | Open | Testing filters by scenario metadata or policy. Mapper inference is now configuration-driven, but reviewed-domain persistence and provenance are not yet enforced across scenarios. Owner: mapper + testing. |

## Remaining Open Risks

- A full real-client business scenario has not been proven green end-to-end in
  this repository without user-assisted verification and map review.
- CAPTCHA or mandatory user verification remains a scenario-design and policy
  boundary, not an automation feature.
- UIA gaps for transient UI can be detected and captured, but semantic
  classification and automatic map repair remain review-gated.
- Vision is proof-only; it cannot recover interactive actions such as click,
  fill, invoke, drag, type, or right-click when UIA/window-message execution is
  unavailable.
- Live testing still needs a real target-window vision proof lane and full
  `WindowBinding` contract enforcement.
- Mapper business inference proposes candidates; reviewed-domain persistence
  into scenarios and provenance enforcement are still incomplete.

## Verification Commands

Latest local verification:

```powershell
pytest client-automation\client-automation-testing\tests client-automation\client-automation-mapper\tests runtime-validation-runner-v2\tests -q
```

Expected result at the time this log was written:

```text
408 passed, 3 skipped
```
