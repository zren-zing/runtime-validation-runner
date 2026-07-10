from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType
from typing import Mapping

from scripts.client_automation_contracts import (
    ArtifactClassification,
    ArtifactKind,
    WindowBinding,
    artifact_default_classification,
)


@dataclass(frozen=True, slots=True)
class TargetSelector:
    exe: str | None = None
    processName: str | None = None
    windowBinding: str | None = None

    def __post_init__(self) -> None:
        provided = tuple(
            value
            for value in (self.exe, self.processName, self.windowBinding)
            if value is not None
        )
        if len(provided) != 1:
            raise ValueError("TargetSelector requires exactly one of exe, processName, or windowBinding")


@dataclass(frozen=True, slots=True)
class ArtifactRecord:
    path: str | Path
    kind: ArtifactKind | str
    classification: ArtifactClassification | str | None = None
    windowBindingId: str | None = None
    metadata: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        kind = ArtifactKind(self.kind)
        classification = (
            artifact_default_classification(kind)
            if self.classification is None
            else ArtifactClassification(self.classification)
        )
        object.__setattr__(self, "kind", kind)
        object.__setattr__(self, "classification", classification)
        object.__setattr__(self, "metadata", _immutable_mapping(self.metadata))


def assert_same_window_binding(
    expected: WindowBinding,
    actual: WindowBinding,
    artifact_name: str,
) -> None:
    if expected.identity_key() != actual.identity_key():
        raise ValueError(f"Artifact '{artifact_name}' window binding mismatch")


def may_upload_artifact(record: ArtifactRecord) -> bool:
    return record.classification is ArtifactClassification.SAFE


def validate_target_window_artifact(
    record: ArtifactRecord,
    active_binding: WindowBinding,
    actual_binding: WindowBinding | None = None,
) -> None:
    if record.windowBindingId is None:
        raise ValueError(f"Artifact '{record.path}' is missing windowBindingId")
    if record.windowBindingId != active_binding.bindingId:
        raise ValueError(f"Artifact '{record.path}' windowBindingId mismatch")
    if actual_binding is not None:
        assert_same_window_binding(active_binding, actual_binding, str(record.path))


def delete_restricted_artifacts(
    records: tuple[ArtifactRecord, ...] | list[ArtifactRecord],
    root: str | Path,
) -> tuple[tuple[Path, ...], tuple[Path, ...]]:
    root_path = Path(root).resolve()
    deleted: list[Path] = []
    skipped: list[Path] = []
    for record in records:
        artifact_path = _artifact_entry_path(record.path, root_path)
        contained_path = _contained_entry_path(artifact_path)
        if record.classification is not ArtifactClassification.RESTRICTED:
            skipped.append(contained_path)
            continue
        if not _is_inside_root(contained_path, root_path) or not artifact_path.exists():
            skipped.append(contained_path)
            continue
        if artifact_path.is_file() or artifact_path.is_symlink():
            artifact_path.unlink()
            deleted.append(contained_path)
        else:
            skipped.append(contained_path)
    return tuple(deleted), tuple(skipped)


def _artifact_entry_path(path: str | Path, root: Path) -> Path:
    artifact_path = Path(path)
    if artifact_path.is_absolute():
        return artifact_path
    return root / artifact_path


def _contained_entry_path(path: Path) -> Path:
    return path.parent.resolve(strict=False) / path.name


def _is_inside_root(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
    except ValueError:
        return False
    return True


def _immutable_mapping(values: Mapping[str, object]) -> Mapping[str, object]:
    return MappingProxyType({key: _freeze_value(value) for key, value in values.items()})


def _freeze_sequence(values: tuple[object, ...] | list[object] | set[object]) -> tuple[object, ...]:
    return tuple(_freeze_value(value) for value in values)


def _freeze_value(value: object) -> object:
    if isinstance(value, Mapping):
        return _immutable_mapping(value)
    if isinstance(value, set):
        try:
            return tuple(_freeze_value(item) for item in sorted(value))
        except TypeError:
            return tuple(_freeze_value(item) for item in value)
    if isinstance(value, (list, tuple)):
        return _freeze_sequence(value)
    return value
