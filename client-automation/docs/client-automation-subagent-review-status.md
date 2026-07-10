# Client Automation SubAgent Review Status

Status: Draft
Date: 2026-07-02

This document records SubAgent review results for `client-automation-testing`
and `client-automation-mapper`. It is application-neutral and excludes product
names, executable paths, window titles, and consumer-specific business terms.

## Review Coverage

- Testing code and architecture review.
- Mapper code and architecture review.
- Standard skill-format review.
- Real-client issue-log verification.

## Fixed In This Pass

| Area | Review finding | Resolution |
| --- | --- | --- |
| Skill format | Top-level `SKILL.md` files did not explicitly state all prohibited paths. | Both skills now forbid bridge drivers, hidden endpoints, hidden protocols, debug-only hooks, source inspection/scanning, full-desktop capture, and unsupported automation lanes. |
| Skill routing | Mapper/testing collaboration triggers were inferable but not explicit. | Both skills now define handoff rules for `infer-business`, `assess-uia-coverage` plus `validate --ci --coverage-snapshot`, `apply-feedback`, and `capture-state`. |
| Reference docs | Reference docs contained stale CLI examples and missing links. | Commands now use `scripts/client_automation_testing.py` and `scripts/client_automation_mapper.py`; missing strategy/testing reference files were added to skill reference folders. |
| Testing coverage governance | `wait_visible` vision fallback churned as unapproved against legacy fallback baselines and waivers. | Coverage baseline comparison now treats reviewed `wait_visible` vision fallback as compatible with the legacy visual-proof baseline identity while still preserving action drift for non-compatible actions. |
| Mapper feedback | `apply-feedback` dropped scenario step, status, severity, hints, evidence, and window binding context. | Generated map patches now preserve those fields for reviewable mapper follow-up. |
| Mapper vision boundary | `discover-vision` accepted artifact payloads without proving target-window ownership. | Visual artifact payloads now fail when `windowBindingId` is missing or mismatched with the selected window binding. |
| Mapper business inference | Executable inference used hard-coded application-like domain rules. | Inference now requires domain rules from fixture/captured metadata and emits an explicit review question when none match. |
| Real-client issue log | The log omitted current live vision, WindowBinding, and reviewed-domain gaps. | `client-automation/docs/client-automation-real-client-issues.md` now includes RC-018 through RC-020 and updated statuses. |

## Still Open

| Area | Remaining issue | Reason it remains open |
| --- | --- | --- |
| Testing live vision | `run --live` still does not execute a real target-window vision proof lane. | Needs a live vision driver contract and window-bound screenshot/OCR/template integration, not a small patch. |
| Testing WindowBinding | Live testing does not enforce the full shared `WindowBinding` contract end-to-end. | Current live binding remains PID-oriented; full binding validation needs integration across CLI, live driver, and evidence boundaries. |
| Reviewed business-domain provenance | Testing can filter by `metadata.businessDomain` or `policy.businessDomain`, but does not prove it was mapper-reviewed. | Requires persisted review metadata/provenance in scenario artifacts and validation rules. |
| Mapper reviewed-domain persistence | `infer-business` emits candidates and review questions but does not merge confirmed domains into map/scenario files. | Needs a review-gated write command and tests proving testing consumes the persisted result. |
| Mapper CLI architecture | The layered split exists, but command orchestration is still concentrated in the CLI wrapper. | Refactoring remains useful but is not required to close the current correctness fixes. |
| Review provenance | `mark-reviewed --reviewer` does not persist reviewer/timestamp provenance. | Needs contract schema extension and migration-safe tests. |
| False-positive nav skipping | Live skip logic is improved but still heuristic. | It should eventually require stronger state proof than current/next target visibility. |

## Verification

Targeted tests added and run during this pass:

```powershell
pytest client-automation\client-automation-testing\tests\test_client_automation_coverage.py -q
pytest client-automation\client-automation-mapper\tests\test_client_automation_mapper_cli.py::test_apply_feedback_writes_reviewable_map_patch client-automation\client-automation-mapper\tests\test_client_automation_mapper_cli.py::test_apply_feedback_preserves_execution_context_for_mapper_followup client-automation\client-automation-mapper\tests\test_client_automation_mapper_cli.py::test_discover_vision_fixture_success client-automation\client-automation-mapper\tests\test_client_automation_mapper_cli.py::test_discover_vision_rejects_artifact_from_different_window_binding client-automation\client-automation-mapper\tests\test_client_automation_mapper_cli.py::test_discover_vision_rejects_artifact_without_window_binding client-automation\client-automation-mapper\tests\test_client_automation_mapper_cli.py::test_discover_vision_rejects_restricted_artifact_without_debug_retention client-automation\client-automation-mapper\tests\test_client_automation_mapper_cli.py::test_discover_vision_debug_retention_allows_restricted_artifact -q
pytest client-automation\client-automation-mapper\tests\test_client_automation_mapper_cli.py::test_infer_business_combines_uia_and_vision_evidence_for_review client-automation\client-automation-mapper\tests\test_client_automation_mapper_cli.py::test_infer_business_asks_disambiguation_when_domains_conflict client-automation\client-automation-mapper\tests\test_client_automation_mapper_cli.py::test_infer_business_requires_configured_domain_rules -q
```

