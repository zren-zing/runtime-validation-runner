from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class DocumentModel:
    path: Path
    api_version: str
    kind: str
    metadata: dict[str, Any]
    raw: dict[str, Any]


@dataclass(frozen=True)
class Scenario(DocumentModel):
    pass


@dataclass(frozen=True)
class LocatorSet(DocumentModel):
    pass


@dataclass(frozen=True)
class RuntimeConfig(DocumentModel):
    pass


@dataclass(frozen=True)
class ActionTrace(DocumentModel):
    pass


@dataclass(frozen=True)
class SafetyReport(DocumentModel):
    pass


@dataclass(frozen=True)
class UniquenessProof(DocumentModel):
    pass


@dataclass(frozen=True)
class RunResult(DocumentModel):
    pass


@dataclass(frozen=True)
class EvidenceBundle(DocumentModel):
    pass


@dataclass(frozen=True)
class ReviewStamp(DocumentModel):
    pass
