from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Mapping

from scripts.client_automation_contracts import (
    CompiledStep,
    FallbackBaseline,
    FallbackBaselineEntry,
    MUTATING_ACTIONS,
    ReviewState,
    UIA_DRIVER,
    VISION_DRIVER,
    VISUAL_PROOF_ACTIONS,
    Waiver,
)


ALLOWED_COVERAGE_STATUSES = frozenset(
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

LEGACY_BASELINE_ACTION = "assert"
LEGACY_BASELINE_COMPATIBLE_ACTIONS = frozenset({"assert", "wait_visible"})
EXTERNAL_INPUT_FALLBACK_ACTIONS = frozenset({"click", "fill", "invoke", "drag", "type", "right_click", "double_click"})

FallbackIdentity = tuple[str, str, str, str, str, str, str | None]
CoverageIdentity = tuple[str, str, str, str | None, str, str, str | None, str | None]
ChangePair = tuple[FallbackIdentity, FallbackIdentity]
WaiverIdentity = tuple[str, str, str, str, str, str]


@dataclass(frozen=True, slots=True)
class CoverageDiscoveryFact:
    exposed: bool = True
    candidate_count: int = 1
    supports_action: bool = True
    assertion_observable: bool = True
    weak: bool = False


@dataclass(frozen=True, slots=True)
class CoverageEntry:
    scenario: str
    stepId: str
    target: str | None
    action: str
    status: str
    driver: str | None
    fallbackDriver: str | None
    variantProfile: str
    reason: str

    def __post_init__(self) -> None:
        if self.status not in ALLOWED_COVERAGE_STATUSES:
            raise ValueError(f"Unknown coverage status '{self.status}'")

    def identity_key(self) -> CoverageIdentity:
        return (
            self.scenario,
            self.stepId,
            self.variantProfile,
            self.target,
            self.action,
            self.status,
            self.driver,
            self.fallbackDriver,
        )


@dataclass(frozen=True, slots=True)
class CoverageComparisonResult:
    added: tuple[FallbackIdentity, ...] = field(default_factory=tuple)
    removed: tuple[FallbackIdentity, ...] = field(default_factory=tuple)
    moved: tuple[ChangePair, ...] = field(default_factory=tuple)
    reclassified: tuple[ChangePair, ...] = field(default_factory=tuple)
    unapproved: tuple[CoverageIdentity, ...] = field(default_factory=tuple)
    expiredWaivers: tuple[WaiverIdentity, ...] = field(default_factory=tuple)

    def __post_init__(self) -> None:
        object.__setattr__(self, "added", tuple(self.added))
        object.__setattr__(self, "removed", tuple(self.removed))
        object.__setattr__(self, "moved", tuple(self.moved))
        object.__setattr__(self, "reclassified", tuple(self.reclassified))
        object.__setattr__(self, "unapproved", tuple(self.unapproved))
        object.__setattr__(self, "expiredWaivers", tuple(self.expiredWaivers))


def evaluate_coverage(
    *,
    scenario: str,
    variantProfile: str,
    compiled_steps: tuple[CompiledStep, ...],
    discovery_results: Mapping[str, CoverageDiscoveryFact | Mapping[str, object]] | None = None,
) -> tuple[CoverageEntry, ...]:
    facts = discovery_results or {}
    entries: list[CoverageEntry] = []
    for step in compiled_steps:
        fact = _coerce_fact(facts.get(step.target)) if step.target is not None else None
        entries.append(_evaluate_step(scenario, variantProfile, step, fact))
    return tuple(entries)


def compare_coverage_to_baseline(
    current: tuple[CoverageEntry, ...],
    *,
    baseline: FallbackBaseline,
    waivers: tuple[Waiver, ...],
    today: str | date,
) -> CoverageComparisonResult:
    today_date = _coerce_date(today)
    baseline_keys = tuple(_fallback_identity_for_baseline(entry) for entry in baseline.entries)
    current_gap_entries = tuple(entry for entry in current if _is_comparable_gap(entry))
    current_gap_keys = tuple(_fallback_identity_for_entry(entry) for entry in current_gap_entries)
    active_waiver_keys, expired_waiver_keys = _partition_waivers(waivers, today_date)

    added = _unapproved_added(current_gap_entries, current_gap_keys, baseline_keys, active_waiver_keys)
    removed = tuple(key for key in baseline_keys if key not in current_gap_keys)
    return CoverageComparisonResult(
        added=added,
        removed=removed,
        moved=_detect_moved(baseline_keys, current_gap_keys),
        reclassified=_detect_reclassified(baseline_keys, current_gap_keys),
        unapproved=_unapproved_entries(current_gap_entries, baseline_keys, active_waiver_keys),
        expiredWaivers=expired_waiver_keys,
    )


def _evaluate_step(
    scenario: str,
    variant_profile: str,
    step: CompiledStep,
    fact: CoverageDiscoveryFact | None,
) -> CoverageEntry:
    if _requires_target(step.action) and step.target is None:
        return _entry(scenario, variant_profile, step, "locator-missing", "target is required")
    if step.via == UIA_DRIVER and fact is None:
        return _entry(scenario, variant_profile, step, "uia-not-exposed", "no UIA discovery result")
    if fact is None:
        return _entry(scenario, variant_profile, step, "covered", "no discovery required")
    if not fact.exposed:
        return _entry(scenario, variant_profile, step, "uia-not-exposed", "target is not exposed through UIA")
    if fact.candidate_count > 1:
        return _entry(scenario, variant_profile, step, "uia-ambiguous", "target matched multiple UIA candidates")
    if step.action in MUTATING_ACTIONS and not fact.supports_action:
        return _entry(scenario, variant_profile, step, "action-unsupported", "UIA action is unsupported")
    if _observability_required(step.action) and not fact.assertion_observable:
        return _unobservable_entry(scenario, variant_profile, step)
    if fact.weak:
        return _entry(scenario, variant_profile, step, "weak-coverage", "coverage is weak")
    return _entry(scenario, variant_profile, step, "covered", "UIA coverage is complete")


def _unobservable_entry(scenario: str, variant_profile: str, step: CompiledStep) -> CoverageEntry:
    if _has_reviewed_vision_fallback(step):
        return _entry(
            scenario,
            variant_profile,
            step,
            "covered-by-vision-fallback",
            "reviewed vision fallback covers unobservable UIA proof",
            fallback_driver=VISION_DRIVER,
        )
    if _is_visual_fallback_candidate(step.action):
        return _entry(
            scenario,
            variant_profile,
            step,
            "vision-fallback-missing",
            "visual proof requires reviewed vision fallback",
        )
    return _entry(scenario, variant_profile, step, "assertion-unobservable", "UIA proof is unobservable")


def _entry(
    scenario: str,
    variant_profile: str,
    step: CompiledStep,
    status: str,
    reason: str,
    *,
    fallback_driver: str | None = None,
) -> CoverageEntry:
    return CoverageEntry(
        scenario=scenario,
        stepId=step.stepId,
        target=step.target,
        action=step.action,
        status=status,
        driver=step.via,
        fallbackDriver=fallback_driver,
        variantProfile=variant_profile,
        reason=reason,
    )


def _coerce_fact(value: CoverageDiscoveryFact | Mapping[str, object] | None) -> CoverageDiscoveryFact | None:
    if value is None or isinstance(value, CoverageDiscoveryFact):
        return value
    if not isinstance(value, Mapping):
        raise ValueError("discovery fact must be a mapping")
    return CoverageDiscoveryFact(
        exposed=_optional_bool(value, "exposed", True),
        candidate_count=_optional_candidate_count(value, "candidate_count", 1),
        supports_action=_optional_bool(value, "supports_action", True),
        assertion_observable=_optional_bool(value, "assertion_observable", True),
        weak=_optional_bool(value, "weak", False),
    )


def _optional_bool(value: Mapping[str, object], key: str, default: bool) -> bool:
    if key not in value:
        return default
    item = value[key]
    if not isinstance(item, bool):
        raise ValueError(f"{key} must be a bool")
    return item


def _optional_candidate_count(value: Mapping[str, object], key: str, default: int) -> int:
    if key not in value:
        return default
    item = value[key]
    if not isinstance(item, int) or isinstance(item, bool):
        raise ValueError(f"{key} must be an int")
    if item < 0:
        raise ValueError(f"{key} must be non-negative")
    return item


def _requires_target(action: str) -> bool:
    return action != "wait"


def _observability_required(action: str) -> bool:
    return action in {"assert", "read", "wait_visible"}


def _is_visual_fallback_candidate(action: str) -> bool:
    return action in VISUAL_PROOF_ACTIONS or action == "wait_visible"


def _has_reviewed_vision_fallback(step: CompiledStep) -> bool:
    if step.fallbackVia != VISION_DRIVER or not _is_visual_fallback_candidate(step.action):
        return False
    if step.locator is None or step.locator.vision is None:
        return False
    return step.locator.vision.review_state in {ReviewState.REVIEWED, ReviewState.CI_APPROVED}


def _is_comparable_gap(entry: CoverageEntry) -> bool:
    return entry.status != "covered"


def _fallback_identity_for_entry(entry: CoverageEntry) -> FallbackIdentity:
    return (
        entry.scenario,
        entry.stepId,
        entry.variantProfile,
        entry.target or "",
        _legacy_baseline_action(entry),
        entry.status,
        entry.fallbackDriver,
    )


def _fallback_identity_for_baseline(entry: FallbackBaselineEntry) -> FallbackIdentity:
    return (
        entry.scenario,
        entry.stepId,
        entry.variantProfile,
        entry.target,
        LEGACY_BASELINE_ACTION,
        entry.gap,
        entry.fallbackDriver,
    )


def _partition_waivers(waivers: tuple[Waiver, ...], today: date) -> tuple[tuple[WaiverIdentity, ...], tuple[WaiverIdentity, ...]]:
    active: list[WaiverIdentity] = []
    expired: list[WaiverIdentity] = []
    for waiver in waivers:
        if _coerce_date(waiver.expiry) < today:
            expired.append(waiver.identity_key())
        else:
            active.append(waiver.identity_key())
    return tuple(active), tuple(expired)


def _unapproved_added(
    current_entries: tuple[CoverageEntry, ...],
    current_keys: tuple[FallbackIdentity, ...],
    baseline_keys: tuple[FallbackIdentity, ...],
    active_waiver_keys: tuple[WaiverIdentity, ...],
) -> tuple[FallbackIdentity, ...]:
    added: list[FallbackIdentity] = []
    for entry, key in zip(current_entries, current_keys):
        if key not in baseline_keys and not _waiver_approves(entry, active_waiver_keys):
            added.append(key)
    return tuple(added)


def _unapproved_entries(
    current_entries: tuple[CoverageEntry, ...],
    baseline_keys: tuple[FallbackIdentity, ...],
    active_waiver_keys: tuple[WaiverIdentity, ...],
) -> tuple[CoverageIdentity, ...]:
    unapproved: list[CoverageIdentity] = []
    for entry in current_entries:
        key = _fallback_identity_for_entry(entry)
        if key not in baseline_keys and not _waiver_approves(entry, active_waiver_keys):
            unapproved.append(entry.identity_key())
    return tuple(unapproved)


def _waiver_approves(entry: CoverageEntry, active_waiver_keys: tuple[WaiverIdentity, ...]) -> bool:
    if entry.fallbackDriver != VISION_DRIVER or _legacy_baseline_action(entry) != LEGACY_BASELINE_ACTION:
        return False
    return (
        entry.scenario,
        entry.stepId,
        entry.variantProfile,
        "coverage-gap",
        entry.target or "",
        entry.status,
    ) in active_waiver_keys


def _legacy_baseline_action(entry: CoverageEntry) -> str:
    if (
        entry.fallbackDriver == VISION_DRIVER
        and entry.status == "covered-by-vision-fallback"
        and entry.action in LEGACY_BASELINE_COMPATIBLE_ACTIONS
    ):
        return LEGACY_BASELINE_ACTION
    return entry.action


def _detect_moved(
    baseline_keys: tuple[FallbackIdentity, ...],
    current_keys: tuple[FallbackIdentity, ...],
) -> tuple[ChangePair, ...]:
    pairs: list[ChangePair] = []
    for baseline_key in baseline_keys:
        for current_key in current_keys:
            if _same_without_target(baseline_key, current_key) and baseline_key[3] != current_key[3]:
                pairs.append((baseline_key, current_key))
    return tuple(pairs)


def _detect_reclassified(
    baseline_keys: tuple[FallbackIdentity, ...],
    current_keys: tuple[FallbackIdentity, ...],
) -> tuple[ChangePair, ...]:
    pairs: list[ChangePair] = []
    for baseline_key in baseline_keys:
        for current_key in current_keys:
            if _same_without_gap_or_action(baseline_key, current_key) and (
                baseline_key[4] != current_key[4] or baseline_key[5] != current_key[5]
            ):
                pairs.append((baseline_key, current_key))
    return tuple(pairs)


def _same_without_target(left: FallbackIdentity, right: FallbackIdentity) -> bool:
    return left[:3] == right[:3] and left[4:] == right[4:]


def _same_without_gap_or_action(left: FallbackIdentity, right: FallbackIdentity) -> bool:
    return left[:4] == right[:4] and left[6] == right[6]


def _coerce_date(value: str | date) -> date:
    if isinstance(value, date):
        return value
    return date.fromisoformat(value)
