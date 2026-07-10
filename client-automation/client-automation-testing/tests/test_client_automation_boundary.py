from __future__ import annotations

import sys
from types import MappingProxyType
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
from scripts.client_automation_boundary import (
    ArtifactRecord,
    TargetSelector,
    assert_same_window_binding,
    delete_restricted_artifacts,
    may_upload_artifact,
    validate_target_window_artifact,
)
from scripts.client_automation_contracts import (
    ArtifactClassification,
    ArtifactKind,
    Bounds,
    WindowBinding,
)


def test_target_selector_rejects_none() -> None:
    with pytest.raises(ValueError, match="exactly one"):
        TargetSelector()


@pytest.mark.parametrize(
    "selector",
    [
        {"exe": "app.exe", "processName": "app"},
        {"exe": "app.exe", "windowBinding": "binding-1"},
        {"processName": "app", "windowBinding": "binding-1"},
        {"exe": "app.exe", "processName": "app", "windowBinding": "binding-1"},
    ],
)
def test_target_selector_rejects_multiple(selector: dict[str, object]) -> None:
    with pytest.raises(ValueError, match="exactly one"):
        TargetSelector(**selector)


@pytest.mark.parametrize(
    "selector",
    [
        TargetSelector(exe="app.exe"),
        TargetSelector(processName="app"),
        TargetSelector(windowBinding="binding-1"),
    ],
)
def test_target_selector_accepts_each_single_selector(selector: TargetSelector) -> None:
    assert selector is not None


@pytest.mark.parametrize(
    "changes",
    [
        {"processId": 101},
        {"windowHandle": "0xdef"},
        {"rootAutomationFingerprint": "root-b"},
        {"bounds": Bounds(1, 2, 800, 600)},
    ],
)
def test_binding_mismatch_detects_identity_drift_with_same_binding_id(changes: dict[str, object]) -> None:
    with pytest.raises(ValueError, match="artifact.png.*window binding mismatch"):
        assert_same_window_binding(_window_binding(), _window_binding(**changes), "artifact.png")


def test_binding_match_accepts_same_identity() -> None:
    assert_same_window_binding(_window_binding(), _window_binding(), "artifact.png")


@pytest.mark.parametrize(
    "kind",
    [
        ArtifactKind.RAW_SCREENSHOT,
        ArtifactKind.OCR_TEXT,
        ArtifactKind.UIA_DUMP,
        ArtifactKind.TEMPLATE_CROP,
    ],
)
def test_artifact_record_defaults_raw_kinds_to_restricted(kind: ArtifactKind) -> None:
    record = ArtifactRecord(path="artifact", kind=kind)

    assert record.classification is ArtifactClassification.RESTRICTED


def test_artifact_record_defaults_coverage_summary_to_safe() -> None:
    record = ArtifactRecord(path="coverage.json", kind=ArtifactKind.COVERAGE_SUMMARY)

    assert record.classification is ArtifactClassification.SAFE


@pytest.mark.parametrize(
    "classification",
    [
        ArtifactClassification.SAFE,
        ArtifactClassification.SENSITIVE_LOCAL,
        ArtifactClassification.RESTRICTED,
    ],
)
def test_artifact_record_accepts_supported_classifications(classification: ArtifactClassification) -> None:
    record = ArtifactRecord(
        path="artifact",
        kind=ArtifactKind.COVERAGE_SUMMARY,
        classification=classification,
    )

    assert record.classification is classification


def test_artifact_record_recursively_freezes_nested_metadata() -> None:
    metadata = {
        "capture": {"driver": "uia"},
        "regions": [{"name": "main"}],
        "states": {"visible", "enabled"},
    }
    record = ArtifactRecord(
        path="artifact",
        kind=ArtifactKind.COVERAGE_SUMMARY,
        metadata=metadata,
    )

    metadata["capture"]["driver"] = "vision"
    metadata["regions"][0]["name"] = "secondary"
    metadata["regions"].append({"name": "extra"})
    metadata["states"].add("focused")

    assert record.metadata["capture"]["driver"] == "uia"
    assert record.metadata["regions"] == ({"name": "main"},)
    assert record.metadata["states"] == ("enabled", "visible")
    assert isinstance(record.metadata, MappingProxyType)


def test_artifact_record_rejects_nested_metadata_assignment() -> None:
    record = ArtifactRecord(
        path="artifact",
        kind=ArtifactKind.COVERAGE_SUMMARY,
        metadata={"capture": {"driver": "uia"}, "regions": [{"name": "main"}]},
    )

    with pytest.raises(TypeError):
        record.metadata["capture"]["driver"] = "vision"
    with pytest.raises(TypeError):
        record.metadata["regions"][0]["name"] = "secondary"


@pytest.mark.parametrize(
    ("classification", "expected"),
    [
        (ArtifactClassification.RESTRICTED, False),
        (ArtifactClassification.SENSITIVE_LOCAL, False),
        (ArtifactClassification.SAFE, True),
    ],
)
def test_may_upload_artifact_enforces_classification_policy(
    classification: ArtifactClassification,
    expected: bool,
) -> None:
    record = ArtifactRecord(
        path="artifact",
        kind=ArtifactKind.COVERAGE_SUMMARY,
        classification=classification,
    )

    assert may_upload_artifact(record) is expected


def test_validate_target_window_artifact_rejects_missing_binding_id() -> None:
    record = ArtifactRecord(path="artifact", kind=ArtifactKind.RAW_SCREENSHOT)

    with pytest.raises(ValueError, match="missing windowBindingId"):
        validate_target_window_artifact(record, _window_binding())


def test_validate_target_window_artifact_rejects_mismatched_binding_id() -> None:
    record = ArtifactRecord(
        path="artifact",
        kind=ArtifactKind.RAW_SCREENSHOT,
        windowBindingId="binding-2",
    )

    with pytest.raises(ValueError, match="windowBindingId mismatch"):
        validate_target_window_artifact(record, _window_binding())


def test_validate_target_window_artifact_accepts_matching_binding_id() -> None:
    record = ArtifactRecord(
        path="artifact",
        kind=ArtifactKind.RAW_SCREENSHOT,
        windowBindingId="binding-1",
    )

    validate_target_window_artifact(record, _window_binding())


def test_validate_target_window_artifact_rejects_actual_binding_identity_drift() -> None:
    record = ArtifactRecord(
        path="artifact",
        kind=ArtifactKind.RAW_SCREENSHOT,
        windowBindingId="binding-1",
    )

    with pytest.raises(ValueError, match="artifact.*window binding mismatch"):
        validate_target_window_artifact(
            record,
            _window_binding(),
            actual_binding=_window_binding(processId=101),
        )


def test_validate_target_window_artifact_accepts_matching_actual_binding_identity() -> None:
    record = ArtifactRecord(
        path="artifact",
        kind=ArtifactKind.RAW_SCREENSHOT,
        windowBindingId="binding-1",
    )

    validate_target_window_artifact(
        record,
        _window_binding(),
        actual_binding=_window_binding(),
    )


def test_delete_restricted_artifacts_deletes_only_restricted_files_inside_root(tmp_path: Path) -> None:
    restricted = tmp_path / "restricted.png"
    safe = tmp_path / "safe.json"
    missing = tmp_path / "missing.png"
    outside = tmp_path.parent / f"{tmp_path.name}-outside.txt"
    traversal = tmp_path / ".." / outside.name
    restricted.write_text("restricted", encoding="utf-8")
    safe.write_text("safe", encoding="utf-8")
    outside.write_text("outside", encoding="utf-8")

    deleted, skipped = delete_restricted_artifacts(
        (
            ArtifactRecord(path=restricted, kind=ArtifactKind.RAW_SCREENSHOT),
            ArtifactRecord(path=safe, kind=ArtifactKind.COVERAGE_SUMMARY),
            ArtifactRecord(path=missing, kind=ArtifactKind.RAW_SCREENSHOT),
            ArtifactRecord(path=outside, kind=ArtifactKind.RAW_SCREENSHOT),
            ArtifactRecord(path=traversal, kind=ArtifactKind.RAW_SCREENSHOT),
        ),
        tmp_path,
    )

    assert deleted == (restricted.resolve(),)
    assert set(skipped) == {safe.resolve(), missing.resolve(), outside.resolve()}
    assert not restricted.exists()
    assert safe.exists()
    assert not missing.exists()
    assert outside.exists()
    outside.unlink()


def test_delete_restricted_artifacts_deletes_in_root_symlink_not_outside_target(tmp_path: Path) -> None:
    outside = tmp_path.parent / f"{tmp_path.name}-outside-target.txt"
    link = tmp_path / "restricted-link.txt"
    outside.write_text("outside", encoding="utf-8")
    try:
        link.symlink_to(outside)
    except OSError as exc:
        outside.unlink()
        pytest.skip(f"symlink creation not permitted: {exc}")

    deleted, skipped = delete_restricted_artifacts(
        (ArtifactRecord(path=link, kind=ArtifactKind.RAW_SCREENSHOT),),
        tmp_path,
    )

    assert deleted == ((link.parent.resolve() / link.name),)
    assert skipped == ()
    assert not link.exists()
    assert outside.exists()
    outside.unlink()


def test_delete_restricted_artifacts_skips_dangling_in_root_symlink(tmp_path: Path) -> None:
    missing_target = tmp_path / "missing-target.txt"
    link = tmp_path / "dangling-link.txt"
    try:
        link.symlink_to(missing_target)
    except OSError as exc:
        pytest.skip(f"symlink creation not permitted: {exc}")

    deleted, skipped = delete_restricted_artifacts(
        (ArtifactRecord(path=link, kind=ArtifactKind.RAW_SCREENSHOT),),
        tmp_path,
    )

    assert deleted == ()
    assert skipped == ((link.parent.resolve() / link.name),)
    assert link.is_symlink()
    assert not missing_target.exists()


def _window_binding(
    *,
    processId: int = 100,
    windowHandle: str = "0xabc",
    windowTitle: str = "Window",
    rootAutomationFingerprint: str = "root-a",
    bounds: Bounds = Bounds(0, 0, 800, 600),
    capturedAt: str = "2026-01-01T00:00:00Z",
) -> WindowBinding:
    return WindowBinding(
        apiVersion="client-automation-contracts.v1",
        bindingId="binding-1",
        processId=processId,
        windowHandle=windowHandle,
        windowTitle=windowTitle,
        rootAutomationFingerprint=rootAutomationFingerprint,
        bounds=bounds,
        capturedAt=capturedAt,
    )


