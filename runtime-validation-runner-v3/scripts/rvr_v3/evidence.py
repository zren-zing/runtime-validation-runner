from __future__ import annotations

import json
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from rvr_v3.sanitizer import sanitize_artifact
from rvr_v3.trace import API_VERSION


@dataclass(frozen=True)
class EvidenceBundle:
    root: Path
    run_id: str

    @classmethod
    def create(cls, output_dir: str | Path, *, run_id: str) -> "EvidenceBundle":
        run_path = Path(run_id)
        if run_path.is_absolute() or len(run_path.parts) != 1 or "\\" in run_id or "/" in run_id:
            raise ValueError(f"Invalid run_id: {run_id}")

        output_root = Path(output_dir).resolve()
        root = (output_root / run_id).resolve()
        if not root.is_relative_to(output_root):
            raise ValueError(f"Invalid run_id: {run_id}")

        bundle = cls(root=root, run_id=run_id)
        bundle.sanitized_dir.mkdir(parents=True, exist_ok=True)
        bundle.restricted_dir.mkdir(parents=True, exist_ok=True)
        return bundle

    @property
    def summary_path(self) -> Path:
        return self.root / "summary.json"

    @property
    def sanitized_dir(self) -> Path:
        return self.root / "sanitized"

    @property
    def restricted_dir(self) -> Path:
        return self.root / "restricted"

    @property
    def trace_path(self) -> Path:
        return self.root / "trace.json"

    def write_summary(
        self,
        *,
        scenario_id: str,
        status: str,
        proof_mode: str,
        sanitized_artifacts: list[str | Path],
        restricted_artifacts: list[str | Path],
        artifact_hashes: dict[str | Path, str] | None = None,
    ) -> dict[str, Any]:
        summary = {
            "apiVersion": API_VERSION,
            "kind": "EvidenceSummary",
            "runId": self.run_id,
            "scenarioId": scenario_id,
            "status": status,
            "proofMode": proof_mode,
            "sanitizedArtifacts": [
                self._existing_artifact_reference(path, self.sanitized_dir, "sanitized")
                for path in sanitized_artifacts
            ],
            "restrictedArtifacts": [
                self._existing_artifact_reference(path, self.restricted_dir, "restricted")
                for path in restricted_artifacts
            ],
        }
        if artifact_hashes:
            summary["artifactHashes"] = {
                self._hashed_artifact_reference(path): digest
                for path, digest in artifact_hashes.items()
            }

        self.root.mkdir(parents=True, exist_ok=True)
        self.summary_path.write_text(
            json.dumps(summary, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        return summary

    def write_sanitized_artifact(self, relative_path: str | Path, content: Any) -> Path:
        return self._write_artifact(self.sanitized_dir, relative_path, sanitize_artifact(content, redact_common_fields=True))

    def write_restricted_artifact(self, relative_path: str | Path, content: Any) -> Path:
        return self._write_artifact(self.restricted_dir, relative_path, content)

    def write_raw_tree_dump(self, relative_path: str | Path, tree: dict[str, Any]) -> Path:
        return self.write_restricted_artifact(relative_path, tree)

    def purge_restricted(self) -> None:
        if self.restricted_dir.exists():
            shutil.rmtree(self.restricted_dir)

    def _write_artifact(self, root: Path, relative_path: str | Path, content: Any) -> Path:
        target = self._resolve_artifact_path(root, relative_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, (dict, list)):
            target.write_text(json.dumps(content, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        else:
            target.write_text(str(content), encoding="utf-8")
        return target

    def _resolve_artifact_path(self, root: Path, relative_path: str | Path) -> Path:
        requested = Path(relative_path)
        if requested.is_absolute():
            raise ValueError(f"Artifact path escapes evidence root: {requested}")
        target = (root / requested).resolve()
        if not target.is_relative_to(self.root.resolve()):
            raise ValueError(f"Artifact path escapes evidence root: {relative_path}")
        if not target.is_relative_to(root.resolve()):
            raise ValueError(f"Artifact path escapes evidence root: {relative_path}")
        return target

    def _existing_artifact_reference(self, path: str | Path, bucket_root: Path, bucket_name: str) -> str:
        if not isinstance(path, Path):
            raise ValueError("Artifact reference must be an existing Path")
        resolved = path.resolve()
        if not resolved.is_file():
            raise ValueError("Artifact reference must be an existing Path")
        if not resolved.is_relative_to(bucket_root.resolve()):
            raise ValueError(f"Expected artifact under {bucket_name}")
        return resolved.relative_to(self.root.resolve()).as_posix()

    def _hashed_artifact_reference(self, path: str | Path) -> str:
        if not isinstance(path, Path):
            raise ValueError("Artifact reference must be an existing Path")
        resolved = path.resolve()
        if not resolved.is_file():
            raise ValueError("Artifact reference must be an existing Path")
        if not (
            resolved.is_relative_to(self.sanitized_dir.resolve())
            or resolved.is_relative_to(self.restricted_dir.resolve())
        ):
            raise ValueError("Expected artifact under sanitized or restricted")
        return resolved.relative_to(self.root.resolve()).as_posix()
