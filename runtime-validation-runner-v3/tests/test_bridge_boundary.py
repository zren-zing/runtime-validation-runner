from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = PROJECT_ROOT.parent
BRIDGE_ROOT = PROJECT_ROOT / "bridge"
BUILD_MANIFEST_NAMES = {
    "CMakeLists.txt",
    "meson.build",
    "BUILD",
    "BUILD.bazel",
}
BUILD_MANIFEST_SUFFIXES = {
    ".cmake",
    ".pro",
    ".pri",
    ".qbs",
    ".vcxproj",
    ".sln",
}
BRIDGE_REFERENCES = (
    "TestBridge",
    "TestBridge.cpp",
    "TestBridge.h",
)


def read_bridge_file(name: str) -> str:
    return (BRIDGE_ROOT / name).read_text(encoding="utf-8")


def test_bridge_files_are_guarded_by_test_bridge_define() -> None:
    for name in ("README.md", "TestBridge.h", "TestBridge.cpp"):
        assert "ENABLE_RVR_V3_TEST_BRIDGE" in read_bridge_file(name)

    header = read_bridge_file("TestBridge.h")
    assert "#ifdef ENABLE_RVR_V3_TEST_BRIDGE" in header
    assert "#endif" in header

    implementation = read_bridge_file("TestBridge.cpp")
    assert "#ifdef ENABLE_RVR_V3_TEST_BRIDGE" in implementation
    assert "#endif" in implementation


def test_bridge_boundary_documents_loopback_token_session_and_release_limits() -> None:
    readme = read_bridge_file("README.md")

    for required_text in (
        "compile only with ENABLE_RVR_V3_TEST_BRIDGE",
        "bind only to 127.0.0.1 or ::1",
        "require per-run token before JSON-RPC methods",
        "reject stale session and wrong window",
        "exclude bridge from release builds",
    ):
        assert required_text in readme


def test_bridge_contract_requires_wait_to_propagate_target_resolution_errors() -> None:
    contract = (PROJECT_ROOT / "docs" / "bridge-contract.md").read_text(encoding="utf-8")
    normalized_contract = " ".join(contract.split())

    assert "wait must fail immediately" in normalized_contract
    assert "ERROR_TARGET_AMBIGUOUS" in normalized_contract
    assert "missing target may remain unsatisfied" in normalized_contract
    assert "wait timeout" in normalized_contract


def test_bridge_skeleton_requires_and_stores_token_in_memory_only() -> None:
    header = read_bridge_file("TestBridge.h")
    implementation = read_bridge_file("TestBridge.cpp")

    assert "startLoopback" in header
    assert "stop()" in header
    assert "isRunning()" in header
    assert "token" in implementation
    assert "token.empty()" in implementation
    assert "std::vector<char> token_" in header
    assert "clearToken()" in header
    assert "std::fill(token_.begin(), token_.end(), '\\0')" in implementation
    assert "clearToken();" in implementation
    assert "token_" in implementation
    assert "token_.clear()" in implementation


def test_bridge_startup_failure_leaves_no_configured_state() -> None:
    implementation = read_bridge_file("TestBridge.cpp")

    assert "void TestBridge::resetInactiveState()" in implementation
    assert "clearToken();" in implementation
    assert "port_ = 0;" in implementation
    assert "running_ = false;" in implementation
    assert "resetInactiveState();" in implementation
    assert "return false;" in implementation

    start_loopback = re.search(
        r"bool TestBridge::startLoopback\(.*?\) \{(?P<body>.*?)\n\}",
        implementation,
        flags=re.DOTALL,
    )
    assert start_loopback is not None

    body = start_loopback.group("body")
    token_assignment = body.index("token_.assign")
    final_return_false = body.rindex("return false;")
    after_assignment = body[token_assignment:final_return_false]

    assert "resetInactiveState();" in after_assignment


def test_release_build_cannot_reference_test_bridge(tmp_path: Path) -> None:
    compiler = shutil.which("g++") or shutil.which("clang++") or shutil.which("c++")
    assert compiler is not None

    source = tmp_path / "release_boundary.cpp"
    source.write_text(
        """
#include "TestBridge.h"

int main() {
    rvr_v3::TestBridge bridge;
    return bridge.isRunning() ? 1 : 0;
}
""".lstrip(),
        encoding="utf-8",
    )

    result = subprocess.run(
        [
            compiler,
            "-std=c++17",
            "-I",
            str(BRIDGE_ROOT),
            str(source),
            "-c",
            "-o",
            str(tmp_path / "release_boundary.o"),
        ],
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode != 0
    assert "rvr_v3" in result.stderr or "TestBridge" in result.stderr


def test_test_bridge_compiles_and_rejects_unimplemented_loopback(tmp_path: Path) -> None:
    compiler = shutil.which("g++") or shutil.which("clang++") or shutil.which("c++")
    assert compiler is not None

    source = tmp_path / "test_bridge_harness.cpp"
    binary = tmp_path / "test_bridge_harness.exe"
    source.write_text(
        """
#include "TestBridge.h"

int main() {
    rvr_v3::TestBridge bridge;
    if (bridge.isRunning()) {
        return 1;
    }
    if (bridge.startLoopback(19001, "")) {
        return 2;
    }
    if (bridge.isRunning()) {
        return 3;
    }
    if (bridge.startLoopback(19001, "token")) {
        return 4;
    }
    if (bridge.isRunning()) {
        return 5;
    }
    bridge.stop();
    return bridge.isRunning() ? 6 : 0;
}
""".lstrip(),
        encoding="utf-8",
    )

    compile_result = subprocess.run(
        [
            compiler,
            "-std=c++17",
            "-DENABLE_RVR_V3_TEST_BRIDGE",
            "-I",
            str(BRIDGE_ROOT),
            str(source),
            str(BRIDGE_ROOT / "TestBridge.cpp"),
            "-o",
            str(binary),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert compile_result.returncode == 0, compile_result.stderr

    run_result = subprocess.run(
        [str(binary)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert run_result.returncode == 0


def iter_build_manifests() -> list[Path]:
    manifests: list[Path] = []
    for path in REPO_ROOT.rglob("*"):
        if not path.is_file():
            continue
        if ".git" in path.parts:
            continue
        if path.name in BUILD_MANIFEST_NAMES or path.suffix in BUILD_MANIFEST_SUFFIXES:
            manifests.append(path)
    return manifests


def test_build_manifests_do_not_unconditionally_wire_test_bridge_into_release_builds() -> None:
    offenders: list[str] = []

    for manifest in iter_build_manifests():
        text = manifest.read_text(encoding="utf-8", errors="ignore")
        references_bridge = any(reference in text for reference in BRIDGE_REFERENCES)
        if references_bridge and "ENABLE_RVR_V3_TEST_BRIDGE" not in text:
            offenders.append(str(manifest.relative_to(REPO_ROOT)))

    assert offenders == []
