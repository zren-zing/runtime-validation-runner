from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable, Mapping, Sequence


@dataclass(frozen=True, slots=True)
class CaptureSessionConfig:
    root: Path
    selector: Mapping[str, object] | None
    window_title: str | None
    timeout_s: float
    interval_s: float
    max_captures: int
    ready_confirm: bool
    capture_visual: bool
    visual_fixture_dir: str | None
    capture_unchanged: bool
    no_write_locators: bool


@dataclass(frozen=True, slots=True)
class CaptureSessionDeps:
    load_existing_pages: Callable[[Path], list[dict[str, object]]]
    load_capture_decisions: Callable[[str | None], tuple[list[dict[str, object]] | None, dict[str, str] | None]]
    wait_for_capture_ready: Callable[[], None]
    iter_uia_samples: Callable[..., Iterable[list[dict[str, object]]]]
    iter_visual_samples: Callable[..., Iterable[bytes]]
    fingerprint_candidates: Callable[[Sequence[Mapping[str, object]]], str]
    derive_regions: Callable[[Sequence[Mapping[str, object]]], list[dict[str, object]]]
    visual_hash: Callable[[bytes], str]
    capture_page_payload: Callable[[str, str, Sequence[Mapping[str, object]]], dict[str, object]]
    write_json_file: Callable[[Path, Mapping[str, object]], dict[str, str] | None]
    write_bytes_file: Callable[[Path, bytes], dict[str, str] | None]
    merge_generated_locators: Callable[[Path, Sequence[Mapping[str, object]]], dict[str, str] | None]
    relative_name: Callable[[Path, Path], str]
    write_pages_yaml: Callable[[Path, Sequence[Mapping[str, object]]], dict[str, str] | None]
    next_capture_decision: Callable[..., dict[str, object]]
    report_capture: Callable[..., None]
    error_factory: Callable[[str, str], dict[str, str]]
    payload_factory: Callable[[str, list[dict[str, object]], list[dict[str, str]]], dict[str, object]]
    emit: Callable[[Mapping[str, object]], None]


def run_capture_session(
    config: CaptureSessionConfig,
    *,
    decisions_path: str | None,
    deps: CaptureSessionDeps,
) -> int:
    evidence_root = config.root / "evidence"
    decisions, decision_error = deps.load_capture_decisions(decisions_path)
    if decision_error is not None:
        deps.emit(deps.payload_factory("failed", [], [decision_error]))
        return 1

    saved_pages = deps.load_existing_pages(config.root)
    seen_fingerprints = {
        str(page.get("fingerprint"))
        for page in saved_pages
        if page.get("fingerprint")
    }
    sample_count = 0
    try:
        sample_iter = None
        visual_iter = None
        previous_visual_hash: str | None = None
        while True:
            if config.max_captures > 0 and sample_count >= config.max_captures:
                break
            if config.ready_confirm and decisions is None:
                deps.wait_for_capture_ready()
            if sample_iter is None:
                sample_iter = deps.iter_uia_samples(
                    selector=config.selector,
                    window_title=config.window_title,
                    timeout_s=config.timeout_s,
                    interval_s=config.interval_s,
                    max_captures=config.max_captures,
                )
            if config.capture_visual and visual_iter is None:
                visual_iter = deps.iter_visual_samples(
                    selector=config.selector,
                    window_title=config.window_title,
                    timeout_s=config.timeout_s,
                    interval_s=config.interval_s,
                    max_captures=config.max_captures,
                    visual_fixture_dir=config.visual_fixture_dir,
                )
            try:
                candidates = next(sample_iter)
            except StopIteration:
                break
            except KeyboardInterrupt:
                break
            fingerprint = deps.fingerprint_candidates(candidates)
            duplicate_fingerprint = fingerprint in seen_fingerprints
            if duplicate_fingerprint and not config.capture_unchanged:
                continue
            visual_bytes = next(visual_iter) if visual_iter is not None else None
            visual_hash = deps.visual_hash(visual_bytes) if visual_bytes is not None else None
            visual_changed = visual_hash is not None and visual_hash != previous_visual_hash
            sample_count += 1
            decision = deps.next_capture_decision(
                decisions,
                sample_count,
                candidates,
                fingerprint,
                ready_confirm=config.ready_confirm,
            )
            action = str(decision.get("action", "save"))
            page_id = str(decision.get("pageId") or f"page-{sample_count:03d}")
            if action == "stop":
                break
            if action == "skip":
                seen_fingerprints.add(fingerprint)
                continue
            if action not in {"save", "merge"}:
                raise ValueError(f"unsupported capture decision action: {action}")

            evidence_path = evidence_root / f"{page_id}.uia.json"
            payload = deps.capture_page_payload(page_id, fingerprint, candidates)
            write_error = deps.write_json_file(evidence_path, payload)
            if write_error is not None:
                deps.emit(deps.payload_factory("failed", saved_pages, [write_error]))
                return 1
            visual_evidence: str | None = None
            if visual_bytes is not None:
                visual_path = evidence_root / f"{page_id}.visual.bin"
                write_error = deps.write_bytes_file(visual_path, visual_bytes)
                if write_error is not None:
                    deps.emit(deps.payload_factory("failed", saved_pages, [write_error]))
                    return 1
                visual_evidence = deps.relative_name(config.root, visual_path)
            if not config.no_write_locators:
                locator_error = deps.merge_generated_locators(config.root, candidates)
                if locator_error is not None:
                    deps.emit(deps.payload_factory("failed", saved_pages, [locator_error]))
                    return 1
            page_entry = {
                "pageId": page_id,
                "fingerprint": fingerprint,
                "candidateCount": len(candidates),
                "regions": deps.derive_regions(candidates),
                "evidence": deps.relative_name(config.root, evidence_path),
                "action": action,
                "signals": {
                    "userReady": bool(config.ready_confirm),
                    "uiaChanged": not duplicate_fingerprint,
                    "visualChanged": bool(visual_changed),
                },
            }
            if visual_hash is not None:
                page_entry["visualHash"] = visual_hash
            if visual_evidence is not None:
                page_entry["visualEvidence"] = visual_evidence
            if duplicate_fingerprint:
                page_entry["duplicateFingerprint"] = True
            if config.ready_confirm:
                page_entry["source"] = "user-ready-confirmed"
            saved_pages.append(page_entry)
            seen_fingerprints.add(fingerprint)
            if visual_hash is not None:
                previous_visual_hash = visual_hash
            pages_error = deps.write_pages_yaml(config.root, saved_pages)
            if pages_error is not None:
                deps.emit(deps.payload_factory("failed", saved_pages, [pages_error]))
                return 1
            deps.report_capture(
                page_entry=page_entry,
                candidates=candidates,
                uia_evidence=deps.relative_name(config.root, evidence_path),
                visual_evidence=visual_evidence,
            )
    except KeyboardInterrupt:
        pass
    except Exception as exc:
        deps.emit(deps.payload_factory("failed", saved_pages, [deps.error_factory("capture-session", str(exc))]))
        return 1

    deps.emit(deps.payload_factory("passed", saved_pages, []))
    return 0
