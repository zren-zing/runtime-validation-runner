from __future__ import annotations

import sys
from dataclasses import FrozenInstanceError
from pathlib import Path

import pytest


SKILL_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = SKILL_ROOT.parent
for module_name in list(sys.modules):
    if module_name == "scripts" or module_name.startswith("scripts."):
        del sys.modules[module_name]
for skill_name in ("client-automation-testing", "client-automation-mapper", "runtime-validation-runner-v2"):
    skill_path = str(REPO_ROOT / skill_name)
    sys.path[:] = [path for path in sys.path if path != skill_path]
sys.path.insert(0, str(SKILL_ROOT))
from scripts.client_automation_contracts import (
    CompiledStep,
    FallbackBaseline,
    FallbackBaselineEntry,
    LocatorDefinition,
    LocatorLaneDefinition,
    ReviewState,
    Waiver,
)
from scripts.client_automation_coverage import (
    ALLOWED_COVERAGE_STATUSES,
    CoverageDiscoveryFact,
    CoverageEntry,
    compare_coverage_to_baseline,
    evaluate_coverage,
)


def test_allowed_statuses_match_documented_coverage_statuses() -> None:
    assert ALLOWED_COVERAGE_STATUSES == frozenset(
        {
            "covered",
            "covered-by-vision-fallback",
            "locator-missing",
            "uia-not-exposed",
            "uia-ambiguous",
            "action-unsupported",
            "physical-input-required",
            "assertion-unobservable",
            "weak-coverage",
            "vision-fallback-missing",
        }
    )


def test_coverage_entry_is_frozen_and_identity_includes_reclassification_fields() -> None:
    entry = _entry(status="covered-by-vision-fallback")

    with pytest.raises(FrozenInstanceError):
        entry.status = "covered"

    assert entry.identity_key() == (
        "login",
        "ready",
        "compact",
        "submit-button",
        "assert",
        "covered-by-vision-fallback",
        "uia",
        "vision",
    )
    assert entry.identity_key() != _entry(target="submit-button-alt", status="covered-by-vision-fallback").identity_key()
    assert entry.identity_key() != _entry(status="assertion-unobservable").identity_key()
    assert entry.identity_key() != _entry(variantProfile="default", status="covered-by-vision-fallback").identity_key()


def test_coverage_entry_rejects_unknown_status() -> None:
    with pytest.raises(ValueError, match="Unknown coverage status"):
        _entry(status="unknown")


def test_evaluate_coverage_produces_deterministic_statuses_for_compiled_steps() -> None:
    steps = (
        _step("covered", "click", "covered-target"),
        _step("missing-target", "click", None),
        _step("not-exposed", "read", "not-exposed-target"),
        _step("ambiguous", "read", "ambiguous-target"),
        _step("unsupported", "click", "unsupported-target"),
        _step("unobservable", "read", "unobservable-target", fallbackVia=None),
        _step("weak", "read", "weak-target"),
        _step("fallback", "assert", "fallback-target", fallbackVia="vision"),
        _step("fallback-missing", "wait_visible", "fallback-missing-target", fallbackVia=None),
    )

    entries = evaluate_coverage(
        scenario="login",
        variantProfile="compact",
        compiled_steps=steps,
        discovery_results={
            "covered-target": _fact(),
            "not-exposed-target": _fact(exposed=False),
            "ambiguous-target": _fact(candidate_count=2),
            "unsupported-target": _fact(supports_action=False),
            "unobservable-target": _fact(assertion_observable=False),
            "weak-target": _fact(weak=True),
            "fallback-target": _fact(assertion_observable=False),
            "fallback-missing-target": _fact(assertion_observable=False),
        },
    )

    assert tuple(entry.stepId for entry in entries) == (
        "covered",
        "missing-target",
        "not-exposed",
        "ambiguous",
        "unsupported",
        "unobservable",
        "weak",
        "fallback",
        "fallback-missing",
    )
    assert tuple(entry.status for entry in entries) == (
        "covered",
        "locator-missing",
        "uia-not-exposed",
        "uia-ambiguous",
        "action-unsupported",
        "assertion-unobservable",
        "weak-coverage",
        "covered-by-vision-fallback",
        "vision-fallback-missing",
    )


def test_evaluate_coverage_treats_right_click_as_covered_when_uia_supports_action() -> None:
    entries = evaluate_coverage(
        scenario="login",
        variantProfile="compact",
        compiled_steps=(_step("open-menu", "right_click", "device-node"),),
        discovery_results={"device-node": _fact(supports_action=True)},
    )

    assert entries[0].status == "covered"
    assert entries[0].reason == "UIA coverage is complete"


def test_evaluate_coverage_accepts_discovery_result_dicts() -> None:
    entries = evaluate_coverage(
        scenario="login",
        variantProfile="compact",
        compiled_steps=(_step("ready", "read", "status-label"),),
        discovery_results={"status-label": {"exposed": True, "candidate_count": 1}},
    )

    assert entries[0].identity_key() == _entry(
        stepId="ready",
        action="read",
        target="status-label",
        status="covered",
        fallbackDriver=None,
    ).identity_key()


@pytest.mark.parametrize(
    ("fact", "message"),
    [
        ({"exposed": "false"}, "exposed must be a bool"),
        ({"supports_action": "0"}, "supports_action must be a bool"),
        ({"assertion_observable": "false"}, "assertion_observable must be a bool"),
        ({"weak": "false"}, "weak must be a bool"),
        ({"candidate_count": "2"}, "candidate_count must be an int"),
        ({"candidate_count": True}, "candidate_count must be an int"),
        ({"candidate_count": -1}, "candidate_count must be non-negative"),
    ],
)
def test_evaluate_coverage_rejects_invalid_discovery_result_mapping_values(
    fact: dict[str, object],
    message: str,
) -> None:
    with pytest.raises(ValueError, match=message):
        evaluate_coverage(
            scenario="login",
            variantProfile="compact",
            compiled_steps=(_step("ready", "read", "status-label"),),
            discovery_results={"status-label": fact},
        )


def test_evaluate_coverage_rejects_non_mapping_discovery_result_payload() -> None:
    with pytest.raises(ValueError, match="discovery fact must be a mapping"):
        evaluate_coverage(
            scenario="login",
            variantProfile="compact",
            compiled_steps=(_step("ready", "read", "status-label"),),
            discovery_results={"status-label": 1},
        )


def test_evaluate_coverage_treats_missing_discovery_fact_as_uia_not_exposed_for_uia_target() -> None:
    entries = evaluate_coverage(
        scenario="login",
        variantProfile="compact",
        compiled_steps=(_step("read-status", "read", "status-label"),),
    )

    assert entries[0].status == "uia-not-exposed"


def test_interactive_gap_is_not_remediated_by_vision_fallback() -> None:
    entries = evaluate_coverage(
        scenario="login",
        variantProfile="compact",
        compiled_steps=(_step("press", "click", "submit-button", fallbackVia="vision"),),
        discovery_results={"submit-button": _fact(exposed=False)},
    )

    assert entries[0].status == "uia-not-exposed"
    assert entries[0].fallbackDriver is None


def test_unobservable_visual_step_with_missing_vision_lane_is_not_covered_by_fallback() -> None:
    entries = evaluate_coverage(
        scenario="login",
        variantProfile="compact",
        compiled_steps=(
            _step(
                "ready",
                "assert",
                "submit-button",
                fallbackVia="vision",
                locator=_locator_without_vision("submit-button"),
            ),
        ),
        discovery_results={"submit-button": _fact(assertion_observable=False)},
    )

    assert entries[0].status == "vision-fallback-missing"
    assert entries[0].fallbackDriver is None


def test_unobservable_visual_step_with_unreviewed_vision_lane_is_not_covered_by_fallback() -> None:
    entries = evaluate_coverage(
        scenario="login",
        variantProfile="compact",
        compiled_steps=(
            _step(
                "ready",
                "wait_visible",
                "submit-button",
                fallbackVia="vision",
                locator=_locator("submit-button", vision_review_state=ReviewState.GENERATED),
            ),
        ),
        discovery_results={"submit-button": _fact(assertion_observable=False)},
    )

    assert entries[0].status == "vision-fallback-missing"
    assert entries[0].fallbackDriver is None


def test_baseline_comparison_passes_approved_baseline_and_reports_no_unapproved_entries() -> None:
    current = (_entry(stepId="ready", status="covered-by-vision-fallback"),)
    baseline = FallbackBaseline(entries=(_baseline_entry("ready", "submit-button", "covered-by-vision-fallback"),))

    result = compare_coverage_to_baseline(current, baseline=baseline, waivers=(), today="2026-07-01")

    assert result.added == ()
    assert result.removed == ()
    assert result.unapproved == ()
    assert result.expiredWaivers == ()


def test_baseline_comparison_passes_active_waiver_without_baseline_entry() -> None:
    current = (_entry(stepId="ready", status="covered-by-vision-fallback"),)
    waiver = _waiver("ready", "submit-button", "covered-by-vision-fallback", expiry="2026-07-02")

    result = compare_coverage_to_baseline(
        current,
        baseline=FallbackBaseline(),
        waivers=(waiver,),
        today="2026-07-01",
    )

    assert result.added == ()
    assert result.unapproved == ()
    assert result.expiredWaivers == ()


def test_baseline_comparison_treats_same_day_waiver_expiry_as_active() -> None:
    current = (_entry(stepId="ready", status="covered-by-vision-fallback"),)
    waiver = _waiver("ready", "submit-button", "covered-by-vision-fallback", expiry="2026-07-01")

    result = compare_coverage_to_baseline(
        current,
        baseline=FallbackBaseline(),
        waivers=(waiver,),
        today="2026-07-01",
    )

    assert result.added == ()
    assert result.unapproved == ()
    assert result.expiredWaivers == ()


def test_baseline_comparison_approves_wait_visible_vision_fallback_by_baseline() -> None:
    current = (_entry(stepId="ready", action="wait_visible", status="covered-by-vision-fallback"),)
    baseline = FallbackBaseline(entries=(_baseline_entry("ready", "submit-button", "covered-by-vision-fallback"),))

    result = compare_coverage_to_baseline(current, baseline=baseline, waivers=(), today="2026-07-01")

    assert result.added == ()
    assert result.removed == ()
    assert result.unapproved == ()


def test_baseline_comparison_approves_wait_visible_vision_fallback_by_waiver() -> None:
    current = (_entry(stepId="ready", action="wait_visible", status="covered-by-vision-fallback"),)
    waiver = _waiver("ready", "submit-button", "covered-by-vision-fallback", expiry="2026-07-02")

    result = compare_coverage_to_baseline(
        current,
        baseline=FallbackBaseline(),
        waivers=(waiver,),
        today="2026-07-01",
    )

    assert result.added == ()
    assert result.unapproved == ()


def test_baseline_comparison_detects_added_unapproved_fallback() -> None:
    current = (_entry(stepId="ready", status="covered-by-vision-fallback"),)

    result = compare_coverage_to_baseline(
        current,
        baseline=FallbackBaseline(),
        waivers=(),
        today="2026-07-01",
    )

    assert result.added == (_fallback_identity("ready", "submit-button", "covered-by-vision-fallback"),)
    assert result.unapproved == (_entry_identity("ready", "submit-button", "covered-by-vision-fallback"),)


def test_baseline_comparison_detects_removed_baseline_fallback() -> None:
    baseline = FallbackBaseline(entries=(_baseline_entry("ready", "submit-button", "covered-by-vision-fallback"),))

    result = compare_coverage_to_baseline(
        (_entry(stepId="ready", status="covered"),),
        baseline=baseline,
        waivers=(),
        today="2026-07-01",
    )

    assert result.removed == (_fallback_identity("ready", "submit-button", "covered-by-vision-fallback"),)


def test_baseline_comparison_detects_reclassified_gap_status() -> None:
    current = (_entry(stepId="ready", status="vision-fallback-missing"),)
    baseline = FallbackBaseline(entries=(_baseline_entry("ready", "submit-button", "covered-by-vision-fallback"),))

    result = compare_coverage_to_baseline(current, baseline=baseline, waivers=(), today="2026-07-01")

    assert result.reclassified == (
        (
            _fallback_identity("ready", "submit-button", "covered-by-vision-fallback"),
            _fallback_identity("ready", "submit-button", "vision-fallback-missing"),
        ),
    )
    assert result.added == (_fallback_identity("ready", "submit-button", "vision-fallback-missing"),)
    assert result.removed == (_fallback_identity("ready", "submit-button", "covered-by-vision-fallback"),)


def test_baseline_comparison_detects_moved_target() -> None:
    current = (_entry(stepId="ready", target="submit-button-alt", status="covered-by-vision-fallback"),)
    baseline = FallbackBaseline(entries=(_baseline_entry("ready", "submit-button", "covered-by-vision-fallback"),))

    result = compare_coverage_to_baseline(current, baseline=baseline, waivers=(), today="2026-07-01")

    assert result.moved == (
        (
            _fallback_identity("ready", "submit-button", "covered-by-vision-fallback"),
            _fallback_identity("ready", "submit-button-alt", "covered-by-vision-fallback"),
        ),
    )
    assert result.added == (_fallback_identity("ready", "submit-button-alt", "covered-by-vision-fallback"),)
    assert result.removed == (_fallback_identity("ready", "submit-button", "covered-by-vision-fallback"),)


def test_baseline_comparison_reports_expired_waiver_and_does_not_approve() -> None:
    current = (_entry(stepId="ready", status="covered-by-vision-fallback"),)
    waiver = _waiver("ready", "submit-button", "covered-by-vision-fallback", expiry="2026-06-30")

    result = compare_coverage_to_baseline(
        current,
        baseline=FallbackBaseline(),
        waivers=(waiver,),
        today="2026-07-01",
    )

    assert result.expiredWaivers == (waiver.identity_key(),)
    assert result.added == (_fallback_identity("ready", "submit-button", "covered-by-vision-fallback"),)
    assert result.unapproved == (_entry_identity("ready", "submit-button", "covered-by-vision-fallback"),)


def test_baseline_comparison_requires_matching_variant_profile_for_approval() -> None:
    current = (_entry(stepId="ready", variantProfile="compact", status="covered-by-vision-fallback"),)
    baseline = FallbackBaseline(
        entries=(
            FallbackBaselineEntry(
                scenario="login",
                stepId="ready",
                variantProfile="default",
                target="submit-button",
                gap="covered-by-vision-fallback",
                fallbackDriver="vision",
            ),
        )
    )
    waiver = _waiver("ready", "submit-button", "covered-by-vision-fallback", variantProfile="default", expiry="2026-07-02")

    result = compare_coverage_to_baseline(current, baseline=baseline, waivers=(waiver,), today="2026-07-01")

    assert result.added == (_fallback_identity("ready", "submit-button", "covered-by-vision-fallback", variantProfile="compact"),)
    assert result.unapproved == (_entry_identity("ready", "submit-button", "covered-by-vision-fallback", variantProfile="compact"),)


def test_baseline_comparison_does_not_silently_approve_action_only_drift() -> None:
    current = (_entry(stepId="ready", action="read", status="covered-by-vision-fallback"),)
    baseline = FallbackBaseline(entries=(_baseline_entry("ready", "submit-button", "covered-by-vision-fallback"),))

    result = compare_coverage_to_baseline(current, baseline=baseline, waivers=(), today="2026-07-01")

    assert result.added == (_fallback_identity("ready", "submit-button", "covered-by-vision-fallback", action="read"),)
    assert result.removed == (_fallback_identity("ready", "submit-button", "covered-by-vision-fallback"),)
    assert result.reclassified == (
        (
            _fallback_identity("ready", "submit-button", "covered-by-vision-fallback"),
            _fallback_identity("ready", "submit-button", "covered-by-vision-fallback", action="read"),
        ),
    )
    assert result.unapproved == (
        _entry_identity("ready", "submit-button", "covered-by-vision-fallback", action="read"),
    )


@pytest.mark.parametrize("fallback_driver", [None, "uia"])
def test_baseline_comparison_does_not_approve_malformed_fallback_driver_with_vision_baseline(
    fallback_driver: str | None,
) -> None:
    current = (_entry(stepId="ready", status="covered-by-vision-fallback", fallbackDriver=fallback_driver),)
    baseline = FallbackBaseline(entries=(_baseline_entry("ready", "submit-button", "covered-by-vision-fallback"),))

    result = compare_coverage_to_baseline(current, baseline=baseline, waivers=(), today="2026-07-01")

    assert result.added == (
        _fallback_identity(
            "ready",
            "submit-button",
            "covered-by-vision-fallback",
            fallbackDriver=fallback_driver,
        ),
    )
    assert result.unapproved == (
        _entry_identity(
            "ready",
            "submit-button",
            "covered-by-vision-fallback",
            fallbackDriver=fallback_driver,
        ),
    )


@pytest.mark.parametrize("fallback_driver", [None, "uia"])
def test_baseline_comparison_does_not_approve_malformed_fallback_driver_with_vision_waiver(
    fallback_driver: str | None,
) -> None:
    current = (_entry(stepId="ready", status="covered-by-vision-fallback", fallbackDriver=fallback_driver),)
    waiver = _waiver("ready", "submit-button", "covered-by-vision-fallback", expiry="2026-07-02")

    result = compare_coverage_to_baseline(
        current,
        baseline=FallbackBaseline(),
        waivers=(waiver,),
        today="2026-07-01",
    )

    assert result.added == (
        _fallback_identity(
            "ready",
            "submit-button",
            "covered-by-vision-fallback",
            fallbackDriver=fallback_driver,
        ),
    )
    assert result.unapproved == (
        _entry_identity(
            "ready",
            "submit-button",
            "covered-by-vision-fallback",
            fallbackDriver=fallback_driver,
        ),
    )


def _fact(
    *,
    exposed: bool = True,
    candidate_count: int = 1,
    supports_action: bool = True,
    assertion_observable: bool = True,
    weak: bool = False,
) -> CoverageDiscoveryFact:
    return CoverageDiscoveryFact(
        exposed=exposed,
        candidate_count=candidate_count,
        supports_action=supports_action,
        assertion_observable=assertion_observable,
        weak=weak,
    )


def _step(
    stepId: str,
    action: str,
    target: str | None,
    *,
    fallbackVia: str | None = None,
    locator: LocatorDefinition | None = None,
) -> CompiledStep:
    return CompiledStep(
        stepId=stepId,
        action=action,
        target=target,
        via="uia",
        fallbackVia=fallbackVia,
        params={},
        locator=locator if locator is not None else _locator(target) if target is not None else None,
    )


def _locator(target: str, *, vision_review_state: ReviewState = ReviewState.REVIEWED) -> LocatorDefinition:
    return LocatorDefinition(
        target=target,
        uia=LocatorLaneDefinition(lane="uia", driver="uia", target=target),
        vision=LocatorLaneDefinition(lane="vision", driver="vision", target=target, review_state=vision_review_state),
    )


def _locator_without_vision(target: str) -> LocatorDefinition:
    return LocatorDefinition(
        target=target,
        uia=LocatorLaneDefinition(lane="uia", driver="uia", target=target),
        vision=None,
    )


def _entry(
    *,
    scenario: str = "login",
    stepId: str = "ready",
    variantProfile: str = "compact",
    target: str | None = "submit-button",
    action: str = "assert",
    status: str = "covered",
    driver: str | None = "uia",
    fallbackDriver: str | None = "vision",
    reason: str = "test",
) -> CoverageEntry:
    return CoverageEntry(
        scenario=scenario,
        stepId=stepId,
        target=target,
        action=action,
        status=status,
        driver=driver,
        fallbackDriver=fallbackDriver,
        variantProfile=variantProfile,
        reason=reason,
    )


def _baseline_entry(
    stepId: str,
    target: str,
    gap: str,
    *,
    variantProfile: str = "compact",
) -> FallbackBaselineEntry:
    return FallbackBaselineEntry(
        scenario="login",
        stepId=stepId,
        variantProfile=variantProfile,
        target=target,
        gap=gap,
        fallbackDriver="vision",
    )


def _waiver(
    stepId: str,
    target: str,
    gap: str,
    *,
    variantProfile: str = "compact",
    expiry: str,
) -> Waiver:
    return Waiver(
        scenario="login",
        stepId=stepId,
        variantProfile=variantProfile,
        scope="coverage-gap",
        target=target,
        gap=gap,
        owner="qa",
        reason="tracked",
        expiry=expiry,
    )


def _fallback_identity(
    stepId: str,
    target: str,
    gap: str,
    *,
    variantProfile: str = "compact",
    action: str = "assert",
    fallbackDriver: str | None = "vision",
) -> tuple[str, str, str, str, str, str, str | None]:
    return ("login", stepId, variantProfile, target, action, gap, fallbackDriver)


def _entry_identity(
    stepId: str,
    target: str,
    status: str,
    *,
    variantProfile: str = "compact",
    action: str = "assert",
    fallbackDriver: str | None = "vision",
) -> tuple[str, str, str, str | None, str, str, str | None, str | None]:
    return ("login", stepId, variantProfile, target, action, status, "uia", fallbackDriver)


