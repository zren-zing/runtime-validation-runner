from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np


@dataclass(frozen=True)
class CaptchaTargetSolution:
    """描述验证码图中的当前拼图位置与目标缺口位置。"""

    visible_piece_x: int
    target_x: int
    visible_piece_score: float
    target_score: float


@dataclass(frozen=True)
class BrightTargetCandidate:
    """描述背景图中识别出的高亮矩形缺口候选。"""

    x: int
    y: int
    width: int
    height: int
    score: float


@dataclass(frozen=True)
class TemplateMatch:
    """描述模板匹配得到的最佳候选位置。"""

    x: int
    y: int
    score: float


def _read_grayscale_image(image_path: Path):
    """以 grayscale 方式读取验证码素材，缺失时显式失败。"""

    resolved_path = image_path.expanduser().resolve()
    if not resolved_path.is_file():
        raise FileNotFoundError(f"captcha image not found: {resolved_path}")

    image = cv2.imread(str(resolved_path), cv2.IMREAD_GRAYSCALE)
    if image is None:
        raise ValueError(f"failed to load captcha image: {resolved_path}")
    return image


def _is_low_information_image(image: np.ndarray, *, min_stddev: float = 1.0) -> bool:
    """在模板匹配前拒绝近乎纯色的低信息量图像。"""

    if image.size == 0:
        return True
    return float(np.std(image)) < min_stddev


def _match_template_x(
    *,
    background: np.ndarray,
    piece: np.ndarray,
    threshold: float,
    min_x: int = 0,
) -> TemplateMatch | None:
    """执行一次模板匹配，并支持跳过左侧已知无效区域。"""

    result = cv2.matchTemplate(background, piece, cv2.TM_CCOEFF_NORMED)
    if result.size == 0:
        return None

    filtered_result = result.copy()
    safe_min_x = max(0, min(int(min_x), filtered_result.shape[1]))
    if safe_min_x > 0:
        filtered_result[:, :safe_min_x] = -1.0

    _, max_value, _, max_location = cv2.minMaxLoc(filtered_result)
    if not np.isfinite(max_value) or max_value <= 0:
        return None
    if max_value < threshold:
        return None
    return TemplateMatch(
        x=int(max_location[0]),
        y=int(max_location[1]),
        score=float(max_value),
    )


def _locate_bright_target_region(
    *,
    background: np.ndarray,
    piece_width: int,
    piece_height: int,
    visible_piece_x: int,
) -> BrightTargetCandidate | None:
    """在可见拼块右侧搜索尺寸相近的高亮矩形缺口候选。"""

    background_mean = float(np.mean(background))
    min_candidate_x = int(visible_piece_x) + max(8, int(piece_width // 3))
    start_threshold = 170
    best_candidate: BrightTargetCandidate | None = None

    for threshold_value in range(start_threshold, 231, 10):
        _, mask = cv2.threshold(background, threshold_value, 255, cv2.THRESH_BINARY)
        component_count, _, component_stats, _ = cv2.connectedComponentsWithStats(mask)

        for index in range(1, int(component_count)):
            x, y, width, height, area = map(int, component_stats[index])
            if x <= min_candidate_x:
                continue
            if width < piece_width * 0.45 or height < piece_height * 0.35:
                continue
            if width > piece_width * 1.8 or height > piece_height * 1.8:
                continue

            fill_ratio = float(area) / max(1.0, float(width * height))
            if fill_ratio < 0.25:
                continue

            region = background[y : y + height, x : x + width]
            region_mean = float(np.mean(region))
            brightness_score = max(
                0.0,
                min(1.0, (region_mean - background_mean) / max(1.0, 255.0 - background_mean)),
            )
            if brightness_score < 0.18:
                continue
            size_score = max(
                0.0,
                1.0
                - (
                    (abs(width - piece_width) / max(1.0, float(piece_width)))
                    + (abs(height - piece_height) / max(1.0, float(piece_height)))
                )
                / 2.0,
            )
            candidate_score = (size_score * 0.65) + (brightness_score * 0.20) + (fill_ratio * 0.15)

            candidate = BrightTargetCandidate(
                x=int(x),
                y=int(y),
                width=int(width),
                height=int(height),
                score=float(candidate_score),
            )
            if best_candidate is None or candidate.score > best_candidate.score:
                best_candidate = candidate

    return best_candidate


def locate_captcha_target_opencv(
    *,
    background_path: Path,
    piece_path: Path,
    threshold: float = 0.5,
) -> CaptchaTargetSolution | None:
    """先定位左侧当前拼图，再在右侧区域搜索真实缺口。"""

    background = _read_grayscale_image(background_path)
    piece = _read_grayscale_image(piece_path)
    background_height, background_width = background.shape[:2]
    piece_height, piece_width = piece.shape[:2]
    if piece_height > background_height or piece_width > background_width:
        raise ValueError("captcha piece image must not exceed background dimensions")
    if _is_low_information_image(background) or _is_low_information_image(piece):
        return None

    first_match = _match_template_x(
        background=background,
        piece=piece,
        threshold=threshold,
    )
    if first_match is None:
        return None

    first_x = int(first_match.x)
    first_y = int(first_match.y)
    first_score = float(first_match.score)
    left_visible_piece_limit = max(piece_width, 16)
    if first_x > left_visible_piece_limit:
        return CaptchaTargetSolution(
            visible_piece_x=0,
            target_x=int(first_x),
            visible_piece_score=float(first_score),
            target_score=float(first_score),
        )

    bright_target_candidate = _locate_bright_target_region(
        background=background,
        piece_width=piece_width,
        piece_height=piece_height,
        visible_piece_x=first_x,
    )
    candidate_match = _match_template_x(
        background=background,
        piece=piece,
        threshold=threshold,
        min_x=first_x + piece_width,
    )
    if bright_target_candidate is None and candidate_match is None:
        return None

    vertical_drift_tolerance = max(6, int(piece_height // 5))
    use_bright_target_candidate = (
        bright_target_candidate is not None
        and (
            candidate_match is None
            or abs(int(candidate_match.y) - first_y) > vertical_drift_tolerance
        )
    )

    if use_bright_target_candidate:
        target_x = int(bright_target_candidate.x)
        target_score = float(bright_target_candidate.score)
    else:
        assert candidate_match is not None
        target_x = int(candidate_match.x)
        target_score = float(candidate_match.score)
    return CaptchaTargetSolution(
        visible_piece_x=int(first_x),
        target_x=int(target_x),
        visible_piece_score=float(first_score),
        target_score=float(target_score),
    )


def solve_captcha_opencv(
    *,
    background_path: Path,
    piece_path: Path,
    threshold: float = 0.5,
) -> int | None:
    """优先使用 OpenCV 计算验证码缺口的目标 x 坐标。"""

    solution = locate_captcha_target_opencv(
        background_path=background_path,
        piece_path=piece_path,
        threshold=threshold,
    )
    if solution is None:
        return None
    return int(solution.target_x)


def solve_captcha_ai(*, background_path: Path, piece_path: Path) -> int | None:
    """保留最小 AI 兜底契约，当前版本不接真实外部模型。"""

    _ = background_path, piece_path
    return None
