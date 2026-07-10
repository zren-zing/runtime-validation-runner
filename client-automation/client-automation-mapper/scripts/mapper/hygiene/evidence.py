from __future__ import annotations

from pathlib import Path
from typing import Callable


def evidence_files(evidence_root: Path) -> list[Path]:
    if not evidence_root.is_dir():
        return []
    root = evidence_root.resolve()
    files: list[Path] = []
    for path in evidence_root.rglob("*"):
        contained = path.parent.resolve(strict=False) / path.name
        if not is_inside(contained, root):
            continue
        if path.is_file() or path.is_symlink():
            files.append(contained)
    return sorted(files)


def delete_evidence_files(
    evidence_root: Path,
    files: list[Path],
    *,
    error_factory: Callable[[str, str], dict[str, str]],
) -> tuple[list[Path], list[dict[str, str]]]:
    root = evidence_root.resolve()
    deleted: list[Path] = []
    errors: list[dict[str, str]] = []
    for path in files:
        contained = path.parent.resolve(strict=False) / path.name
        if not is_inside(contained, root):
            continue
        try:
            if contained.is_file() or contained.is_symlink():
                contained.unlink()
                deleted.append(contained)
        except OSError as exc:
            errors.append(error_factory(str(contained), f"failed to delete evidence: {exc}"))
    return deleted, errors


def unsafe_evidence_root_error(
    evidence_root: Path,
    *,
    error_factory: Callable[[str, str], dict[str, str]],
) -> dict[str, str] | None:
    if not evidence_root.exists() and not evidence_root.is_symlink():
        return None
    is_junction = getattr(evidence_root, "is_junction", lambda: False)
    if evidence_root.is_symlink() or is_junction():
        return error_factory(str(evidence_root), "evidence root is unsafe to traverse")
    return None


def remove_empty_dirs(evidence_root: Path) -> None:
    if not evidence_root.is_dir():
        return
    for path in sorted(evidence_root.rglob("*"), reverse=True):
        if path.is_dir():
            try:
                path.rmdir()
            except OSError:
                pass


def is_inside(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
    except ValueError:
        return False
    return True
