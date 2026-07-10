from __future__ import annotations

import sys
from pathlib import Path

import cv2
import numpy as np


SKILL_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = SKILL_ROOT.parent
for module_name in list(sys.modules):
    if module_name == "scripts" or module_name.startswith("scripts."):
        del sys.modules[module_name]
for skill_name in ("client-automation-testing", "client-automation-mapper", "runtime-validation-runner-v2"):
    skill_path = str(REPO_ROOT / skill_name)
    sys.path[:] = [path for path in sys.path if path != skill_path]
sys.path.insert(0, str(SKILL_ROOT))
import scripts.captcha_solver as solver_module

locate_captcha_target_opencv = solver_module.locate_captcha_target_opencv
solve_captcha_ai = solver_module.solve_captcha_ai
solve_captcha_opencv = solver_module.solve_captcha_opencv


def _write_fixture_images(base_dir: Path, *, x_offset: int) -> tuple[Path, Path]:
    rng = np.random.default_rng(20260416)
    background = rng.integers(0, 256, size=(96, 240), dtype=np.uint8)
    piece = background[28:56, x_offset : x_offset + 28].copy()
    piece[0, 0] = 255 - int(piece[0, 0])
    background[28:56, x_offset : x_offset + 28] = piece

    background_path = base_dir / "background.png"
    piece_path = base_dir / "piece.png"
    assert cv2.imwrite(str(background_path), background)
    assert cv2.imwrite(str(piece_path), piece)
    return background_path, piece_path


def _write_duplicate_piece_fixture(
    base_dir: Path,
    *,
    visible_x: int,
    target_x: int,
) -> tuple[Path, Path]:
    rng = np.random.default_rng(20260416)
    background = rng.integers(0, 256, size=(96, 240), dtype=np.uint8)
    piece = rng.integers(0, 256, size=(28, 28), dtype=np.uint8)

    background[28:56, visible_x : visible_x + 28] = piece
    background[28:56, target_x : target_x + 28] = np.clip(
        piece.astype(np.int16) - 20,
        0,
        255,
    ).astype(np.uint8)

    background_path = base_dir / "background-duplicate-piece.png"
    piece_path = base_dir / "piece-duplicate-piece.png"
    assert cv2.imwrite(str(background_path), background)
    assert cv2.imwrite(str(piece_path), piece)
    return background_path, piece_path


def _write_bright_target_fixture(
    base_dir: Path,
    *,
    visible_x: int,
    target_x: int,
) -> tuple[Path, Path]:
    background = np.tile(np.linspace(24, 156, 472, dtype=np.uint8), (226, 1))
    piece = np.tile(np.linspace(36, 92, 75, dtype=np.uint8), (75, 1))

    background[98:173, visible_x : visible_x + 75] = piece
    background[98:173, target_x : target_x + 75] = 212

    background_path = base_dir / "background-bright-target.png"
    piece_path = base_dir / "piece-bright-target.png"
    assert cv2.imwrite(str(background_path), background)
    assert cv2.imwrite(str(piece_path), piece)
    return background_path, piece_path


def test_opencv_solver_returns_x_offset_for_generated_fixture_images(tmp_path: Path) -> None:
    background_path, piece_path = _write_fixture_images(tmp_path, x_offset=132)

    x_offset = solve_captcha_opencv(background_path=background_path, piece_path=piece_path)

    assert x_offset == 132


def test_opencv_solver_ignores_visible_piece_and_returns_gap_x_offset(tmp_path: Path) -> None:
    background_path, piece_path = _write_duplicate_piece_fixture(
        tmp_path,
        visible_x=8,
        target_x=132,
    )

    x_offset = solve_captcha_opencv(background_path=background_path, piece_path=piece_path)

    assert x_offset == 132


def test_locate_captcha_target_reports_visible_piece_and_gap_offsets(tmp_path: Path) -> None:
    background_path, piece_path = _write_duplicate_piece_fixture(
        tmp_path,
        visible_x=8,
        target_x=132,
    )

    solution = locate_captcha_target_opencv(
        background_path=background_path,
        piece_path=piece_path,
    )

    assert solution is not None
    assert solution.visible_piece_x == 8
    assert solution.target_x == 132


def test_locate_bright_target_region_returns_gap_left_edge_when_gap_is_highlighted(
    tmp_path: Path,
) -> None:
    background_path, piece_path = _write_bright_target_fixture(
        tmp_path,
        visible_x=10,
        target_x=93,
    )

    background = solver_module._read_grayscale_image(background_path)
    piece = solver_module._read_grayscale_image(piece_path)
    candidate = solver_module._locate_bright_target_region(
        background=background,
        piece_width=piece.shape[1],
        piece_height=piece.shape[0],
        visible_piece_x=10,
    )

    assert candidate is not None
    assert candidate.x == 93


def test_locate_captcha_target_prefers_bright_region_candidate_when_template_retry_is_misaligned(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    background_path, piece_path = _write_duplicate_piece_fixture(
        tmp_path,
        visible_x=10,
        target_x=132,
    )

    match_results = iter(
        [
            solver_module.TemplateMatch(x=10, y=98, score=1.0),
            solver_module.TemplateMatch(x=169, y=142, score=0.95),
        ]
    )

    monkeypatch.setattr(
        solver_module,
        "_match_template_x",
        lambda **kwargs: next(match_results),
    )
    monkeypatch.setattr(
        solver_module,
        "_locate_bright_target_region",
        lambda **kwargs: solver_module.BrightTargetCandidate(x=93, y=98, width=75, height=75, score=0.91),
    )

    solution = solver_module.locate_captcha_target_opencv(
        background_path=background_path,
        piece_path=piece_path,
    )

    assert solution is not None
    assert solution.visible_piece_x == 10
    assert solution.target_x == 93


def test_opencv_solver_returns_none_for_black_images(tmp_path: Path) -> None:
    background = np.zeros((96, 240), dtype=np.uint8)
    piece = np.zeros((28, 28), dtype=np.uint8)
    background_path = tmp_path / "background-black.png"
    piece_path = tmp_path / "piece-black.png"
    assert cv2.imwrite(str(background_path), background)
    assert cv2.imwrite(str(piece_path), piece)

    x_offset = solve_captcha_opencv(background_path=background_path, piece_path=piece_path)

    assert x_offset is None


def test_opencv_solver_returns_none_for_low_information_piece(tmp_path: Path) -> None:
    rng = np.random.default_rng(20260416)
    background = rng.integers(0, 256, size=(96, 240), dtype=np.uint8)
    piece = np.full((28, 28), 32, dtype=np.uint8)
    background_path = tmp_path / "background-random.png"
    piece_path = tmp_path / "piece-flat.png"
    assert cv2.imwrite(str(background_path), background)
    assert cv2.imwrite(str(piece_path), piece)

    x_offset = solve_captcha_opencv(background_path=background_path, piece_path=piece_path)

    assert x_offset is None


def test_ai_solver_placeholder_returns_none_without_provider(tmp_path: Path) -> None:
    background_path, piece_path = _write_fixture_images(tmp_path, x_offset=64)

    x_offset = solve_captcha_ai(background_path=background_path, piece_path=piece_path)

    assert x_offset is None


