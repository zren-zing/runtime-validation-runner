from __future__ import annotations

import hashlib
import importlib
import json
from pathlib import Path
from typing import Any

import pytest


SECRET_VALUE = "pin-123456"


def require_attr(module_name: str, name: str) -> Any:
    try:
        module = importlib.import_module(module_name)
    except ModuleNotFoundError as error:
        pytest.fail(f"Missing module {module_name}: {error}")
    if not hasattr(module, name):
        pytest.fail(f"Missing {module_name}.{name}")
    return getattr(module, name)


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def test_evidence_bundle_has_summary_restricted_and_sanitized_roots(tmp_path: Path) -> None:
    EvidenceBundle = require_attr("rvr_v3.evidence", "EvidenceBundle")

    bundle = EvidenceBundle.create(tmp_path / "evidence", run_id="run-001")
    sanitized_path = bundle.write_sanitized_artifact("state.json", {"page": "login"})
    restricted_path = bundle.write_raw_tree_dump("tree.json", {"raw": True})
    bundle.write_summary(
        scenario_id="scenario.login",
        status="passed",
        proof_mode="fixture",
        sanitized_artifacts=[sanitized_path],
        restricted_artifacts=[restricted_path],
    )

    assert bundle.root == tmp_path / "evidence" / "run-001"
    assert bundle.summary_path == bundle.root / "summary.json"
    assert bundle.sanitized_dir == bundle.root / "sanitized"
    assert bundle.restricted_dir == bundle.root / "restricted"
    assert bundle.trace_path == bundle.root / "trace.json"
    assert bundle.summary_path.is_file()
    assert bundle.sanitized_dir.is_dir()
    assert bundle.restricted_dir.is_dir()
    assert read_json(bundle.summary_path) == {
        "apiVersion": "runtime-validation-runner-v3/v1",
        "kind": "EvidenceSummary",
        "runId": "run-001",
        "scenarioId": "scenario.login",
        "status": "passed",
        "proofMode": "fixture",
        "sanitizedArtifacts": ["sanitized/state.json"],
        "restrictedArtifacts": ["restricted/tree.json"],
    }


@pytest.mark.parametrize("run_id", ("../outside", "nested/run", r"nested\run"))
def test_evidence_bundle_rejects_run_id_traversal(tmp_path: Path, run_id: str) -> None:
    EvidenceBundle = require_attr("rvr_v3.evidence", "EvidenceBundle")

    with pytest.raises(ValueError, match="Invalid run_id"):
        EvidenceBundle.create(tmp_path / "evidence", run_id=run_id)


def test_evidence_bundle_rejects_absolute_run_id(tmp_path: Path) -> None:
    EvidenceBundle = require_attr("rvr_v3.evidence", "EvidenceBundle")

    with pytest.raises(ValueError, match="Invalid run_id"):
        EvidenceBundle.create(tmp_path / "evidence", run_id=str(tmp_path / "outside"))


def test_trace_redacts_secret_values(tmp_path: Path) -> None:
    write_trace = require_attr("rvr_v3.trace", "write_trace")
    read_trace = require_attr("rvr_v3.trace", "read_trace")
    redacted = require_attr("rvr_v3.trace", "REDACTED_SECRET_MARKER")

    path = tmp_path / "trace.json"
    evidence_root = tmp_path / "evidence" / "run-001"
    artifact_path = evidence_root / "sanitized" / "state.json"
    artifact_path.parent.mkdir(parents=True)
    artifact_path.write_text("{}", encoding="utf-8")
    trace = write_trace(
        path,
        run_id="run-001",
        scenario_id="scenario.login",
        status="passed",
        proof_mode="fixture",
        entries=[
            {
                "action": "type",
                "target": "login.pin",
                "secret": True,
                "value": SECRET_VALUE,
                "nested": {"secretValue": SECRET_VALUE},
            }
        ],
        artifact_hashes={artifact_path: "abc123"},
        evidence_root=evidence_root,
    )

    serialized = path.read_text(encoding="utf-8")
    assert SECRET_VALUE not in serialized
    assert redacted in serialized
    assert trace["entries"][0]["value"] == redacted
    assert trace["entries"][0]["nested"]["secretValue"] == redacted
    assert read_trace(path) == trace
    assert trace["apiVersion"] == "runtime-validation-runner-v3/v1"
    assert trace["kind"] == "ActionTrace"
    assert trace["runId"] == "run-001"
    assert trace["scenarioId"] == "scenario.login"
    assert trace["status"] == "passed"
    assert trace["proofMode"] == "fixture"
    assert trace["artifactHashes"] == {"sanitized/state.json": "abc123"}


def test_trace_rejects_raw_string_artifact_hash_key_without_writing(tmp_path: Path) -> None:
    write_trace = require_attr("rvr_v3.trace", "write_trace")

    path = tmp_path / "trace.json"

    with pytest.raises(ValueError, match="Artifact hash key must be an existing Path"):
        write_trace(
            path,
            run_id="run-001",
            scenario_id="scenario.login",
            status="failed",
            proof_mode="fixture",
            entries=[],
            artifact_hashes={"token=raw-secret": "abc"},
        )

    assert not path.exists()


def test_trace_writes_artifact_hash_paths_as_safe_relative_refs(tmp_path: Path) -> None:
    write_trace = require_attr("rvr_v3.trace", "write_trace")

    path = tmp_path / "trace.json"
    evidence_root = tmp_path / "evidence" / "run-001"
    sanitized_path = evidence_root / "sanitized" / "state.json"
    restricted_path = evidence_root / "restricted" / "tree.json"
    sanitized_path.parent.mkdir(parents=True)
    restricted_path.parent.mkdir(parents=True)
    sanitized_path.write_text("{}", encoding="utf-8")
    restricted_path.write_text("{}", encoding="utf-8")

    trace = write_trace(
        path,
        run_id="run-001",
        scenario_id="scenario.login",
        status="passed",
        proof_mode="fixture",
        entries=[],
        artifact_hashes={sanitized_path: "sanitized-digest", restricted_path: "restricted-digest"},
        evidence_root=evidence_root,
    )

    assert trace["artifactHashes"] == {
        "sanitized/state.json": "sanitized-digest",
        "restricted/tree.json": "restricted-digest",
    }
    assert read_json(path)["artifactHashes"] == trace["artifactHashes"]


def test_trace_rejects_artifact_hash_path_outside_evidence_root(tmp_path: Path) -> None:
    write_trace = require_attr("rvr_v3.trace", "write_trace")

    path = tmp_path / "trace.json"
    evidence_root = tmp_path / "evidence" / "run-001"
    outside_path = tmp_path / "outside.txt"
    outside_path.write_text("raw", encoding="utf-8")

    with pytest.raises(ValueError, match="Artifact hash path must be under evidence root"):
        write_trace(
            path,
            run_id="run-001",
            scenario_id="scenario.login",
            status="failed",
            proof_mode="fixture",
            entries=[],
            artifact_hashes={outside_path: "abc"},
            evidence_root=evidence_root,
        )

    assert not path.exists()


def test_trace_redacts_arbitrary_strings_in_secret_entries(tmp_path: Path) -> None:
    write_trace = require_attr("rvr_v3.trace", "write_trace")
    redacted = require_attr("rvr_v3.trace", "REDACTED_SECRET_MARKER")

    path = tmp_path / "trace.json"
    trace = write_trace(
        path,
        run_id="run-001",
        scenario_id="scenario.login",
        status="passed",
        proof_mode="fixture",
        entries=[
            {
                "action": "type",
                "target": "login.pin",
                "secret": True,
                "secretRef": "PIN_CODE",
                "secret_ref": "LEGACY_PIN_CODE",
                "note": "raw-secret-note",
                "metadata": {"comment": "raw-secret-comment"},
            }
        ],
    )

    serialized = path.read_text(encoding="utf-8")
    assert "raw-secret-note" not in serialized
    assert "raw-secret-comment" not in serialized
    assert trace["entries"][0]["action"] == "type"
    assert trace["entries"][0]["target"] == "login.pin"
    assert trace["entries"][0]["secret"] is True
    assert trace["entries"][0]["secretRef"] == "PIN_CODE"
    assert trace["entries"][0]["secret_ref"] == "LEGACY_PIN_CODE"
    assert trace["entries"][0]["note"] == redacted
    assert trace["entries"][0]["metadata"]["comment"] == redacted


def test_raw_tree_dump_only_written_under_restricted(tmp_path: Path) -> None:
    EvidenceBundle = require_attr("rvr_v3.evidence", "EvidenceBundle")

    bundle = EvidenceBundle.create(tmp_path / "evidence", run_id="run-001")
    tree_path = bundle.write_raw_tree_dump("tree.json", {"raw": {"text": "private tree"}})
    bundle.write_sanitized_artifact("state.json", {"page": "login"})

    assert tree_path == bundle.restricted_dir / "tree.json"
    assert tree_path.is_file()
    assert not (bundle.sanitized_dir / "tree.json").exists()
    assert "private tree" not in (bundle.sanitized_dir / "state.json").read_text(encoding="utf-8")


def test_exportable_summary_never_embeds_raw_tree_or_log_content(tmp_path: Path) -> None:
    EvidenceBundle = require_attr("rvr_v3.evidence", "EvidenceBundle")

    bundle = EvidenceBundle.create(tmp_path / "evidence", run_id="run-001")
    raw_tree = {"raw": {"text": "account balance 999"}}
    raw_log = "token=should-not-export"
    tree_path = bundle.write_raw_tree_dump("tree.json", raw_tree)
    log_path = bundle.write_restricted_artifact("logs/run.log", raw_log)
    bundle.write_summary(
        scenario_id="scenario.login",
        status="failed",
        proof_mode="fixture",
        sanitized_artifacts=[],
        restricted_artifacts=[tree_path, log_path],
    )

    summary_text = bundle.summary_path.read_text(encoding="utf-8")
    assert "account balance 999" not in summary_text
    assert "token=should-not-export" not in summary_text
    summary = read_json(bundle.summary_path)
    assert summary["restrictedArtifacts"] == ["restricted/tree.json", "restricted/logs/run.log"]


def test_summary_rejects_raw_content_string_artifact_references(tmp_path: Path) -> None:
    EvidenceBundle = require_attr("rvr_v3.evidence", "EvidenceBundle")

    bundle = EvidenceBundle.create(tmp_path / "evidence", run_id="run-001")

    with pytest.raises(ValueError, match="Artifact reference must be an existing Path"):
        bundle.write_summary(
            scenario_id="scenario.login",
            status="failed",
            proof_mode="fixture",
            sanitized_artifacts=[],
            restricted_artifacts=["token=should-not-export"],
        )

    assert not bundle.summary_path.exists()


def test_summary_enforces_artifact_bucket_correctness(tmp_path: Path) -> None:
    EvidenceBundle = require_attr("rvr_v3.evidence", "EvidenceBundle")

    bundle = EvidenceBundle.create(tmp_path / "evidence", run_id="run-001")
    sanitized_path = bundle.write_sanitized_artifact("state.json", {"page": "login"})
    restricted_path = bundle.write_restricted_artifact("logs/run.log", "raw log")
    non_bucket_path = bundle.root / "other.txt"
    non_bucket_path.write_text("not an artifact bucket", encoding="utf-8")

    with pytest.raises(ValueError, match="Expected artifact under sanitized"):
        bundle.write_summary(
            scenario_id="scenario.login",
            status="failed",
            proof_mode="fixture",
            sanitized_artifacts=[restricted_path],
            restricted_artifacts=[],
        )
    with pytest.raises(ValueError, match="Expected artifact under restricted"):
        bundle.write_summary(
            scenario_id="scenario.login",
            status="failed",
            proof_mode="fixture",
            sanitized_artifacts=[],
            restricted_artifacts=[sanitized_path],
        )
    with pytest.raises(ValueError, match="Expected artifact under sanitized or restricted"):
        bundle.write_summary(
            scenario_id="scenario.login",
            status="failed",
            proof_mode="fixture",
            sanitized_artifacts=[],
            restricted_artifacts=[],
            artifact_hashes={non_bucket_path: "digest"},
        )


def test_purge_deletes_restricted_artifacts(tmp_path: Path) -> None:
    EvidenceBundle = require_attr("rvr_v3.evidence", "EvidenceBundle")

    bundle = EvidenceBundle.create(tmp_path / "evidence", run_id="run-001")
    restricted_path = bundle.write_restricted_artifact("logs/run.log", "raw log")
    sanitized_path = bundle.write_sanitized_artifact("state.json", {"page": "login"})

    bundle.purge_restricted()

    assert not restricted_path.exists()
    assert not bundle.restricted_dir.exists()
    assert sanitized_path.exists()
    assert bundle.summary_path.parent.exists()


def test_restricted_paths_are_relative_to_evidence_root(tmp_path: Path) -> None:
    EvidenceBundle = require_attr("rvr_v3.evidence", "EvidenceBundle")

    bundle = EvidenceBundle.create(tmp_path / "evidence", run_id="run-001")
    tree_path = bundle.write_raw_tree_dump("nested/tree.json", {"raw": True})
    digest = hashlib.sha256(tree_path.read_bytes()).hexdigest()
    summary = bundle.write_summary(
        scenario_id="scenario.login",
        status="failed",
        proof_mode="fixture",
        sanitized_artifacts=[],
        restricted_artifacts=[tree_path],
        artifact_hashes={tree_path: digest},
    )

    assert summary["restrictedArtifacts"] == ["restricted/nested/tree.json"]
    assert summary["artifactHashes"] == {"restricted/nested/tree.json": digest}

    with pytest.raises(ValueError, match="escapes evidence root"):
        bundle.write_restricted_artifact("../outside.log", "bad")
