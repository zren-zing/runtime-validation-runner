from __future__ import annotations

import ctypes
import io
from pathlib import Path
from typing import Iterable, Mapping

from scripts.mapper.uia_discovery import safe_int_attr, wait_for_uia_window


PW_RENDERFULLCONTENT = 0x00000002
BI_RGB = 0


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", ctypes.c_uint32),
        ("biWidth", ctypes.c_long),
        ("biHeight", ctypes.c_long),
        ("biPlanes", ctypes.c_ushort),
        ("biBitCount", ctypes.c_ushort),
        ("biCompression", ctypes.c_uint32),
        ("biSizeImage", ctypes.c_uint32),
        ("biXPelsPerMeter", ctypes.c_long),
        ("biYPelsPerMeter", ctypes.c_long),
        ("biClrUsed", ctypes.c_uint32),
        ("biClrImportant", ctypes.c_uint32),
    ]


class BITMAPINFO(ctypes.Structure):
    _fields_ = [
        ("bmiHeader", BITMAPINFOHEADER),
        ("bmiColors", ctypes.c_uint32 * 3),
    ]


def iter_capture_session_visual_samples(
    *,
    selector: Mapping[str, object] | None,
    window_title: str | None,
    timeout_s: float,
    interval_s: float,
    max_captures: int,
    visual_fixture_dir: str | None = None,
) -> Iterable[bytes]:
    import time

    if visual_fixture_dir is not None:
        fixture_dir = Path(visual_fixture_dir)
        if not fixture_dir.is_dir():
            raise FileNotFoundError(f"visual fixture directory not found: {fixture_dir}")
        files = sorted(path for path in fixture_dir.iterdir() if path.is_file())
        if not files:
            raise RuntimeError(f"visual fixture directory has no files: {fixture_dir}")
        if max_captures > 0 and len(files) < max_captures:
            raise RuntimeError(
                f"visual fixture directory has {len(files)} files but max captures requires {max_captures}"
            )
        capture_limit = max_captures if max_captures > 0 else len(files)
        for path in files[:capture_limit]:
            yield path.read_bytes()
        if max_captures <= 0:
            raise RuntimeError(f"visual fixture directory exhausted after {len(files)} files")
        return

    capture_count = 0
    while max_captures <= 0 or capture_count < max_captures:
        capture_count += 1
        yield capture_live_visual_sample(
            selector=selector,
            window_title=window_title,
            timeout_s=timeout_s,
        )
        if max_captures > 0 and capture_count >= max_captures:
            break
        time.sleep(max(0.1, float(interval_s)))


def capture_live_visual_sample(
    *,
    selector: Mapping[str, object] | None,
    window_title: str | None,
    timeout_s: float,
) -> bytes:
    if selector is None:
        raise ValueError("target selector is required for live visual capture")
    try:
        import uiautomation as auto
    except ImportError as exc:  # pragma: no cover - environment dependency
        raise RuntimeError("uiautomation is required for live visual capture") from exc

    selector_type = str(selector["type"])
    selector_value = str(selector["value"])
    if selector_type == "exe":
        raise ValueError("live visual capture requires --pid or --process-name after the application is running")
    if selector_type == "pid":
        window = wait_for_uia_window(
            auto=auto,
            process_id=int(selector_value),
            title_pattern=window_title,
            timeout_s=timeout_s,
        )
    elif selector_type == "process-name":
        window = wait_for_uia_window(
            auto=auto,
            process_name=selector_value,
            title_pattern=window_title,
            timeout_s=timeout_s,
        )
    else:
        raise ValueError("live visual capture supports --pid or --process-name")
    if window is None:
        raise RuntimeError("target window was not found for live visual capture")
    return capture_uia_window_png(window)


def capture_uia_window_png(window: object) -> bytes:
    image = capture_uia_window_image(window)
    output = io.BytesIO()
    image.save(output, format="PNG")
    return output.getvalue()


def capture_uia_window_image(window: object):
    try:
        from PIL import Image
    except ImportError as exc:  # pragma: no cover - environment dependency
        raise RuntimeError("Pillow is required for live visual capture") from exc

    user32 = getattr(getattr(ctypes, "windll", None), "user32", None)
    gdi32 = getattr(getattr(ctypes, "windll", None), "gdi32", None)
    if user32 is None or gdi32 is None:
        raise RuntimeError("user32/gdi32 is required for live visual capture")

    user32.GetWindowDC.argtypes = [ctypes.c_void_p]
    user32.GetWindowDC.restype = ctypes.c_void_p
    user32.ReleaseDC.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    user32.ReleaseDC.restype = ctypes.c_int
    user32.PrintWindow.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint]
    user32.PrintWindow.restype = ctypes.c_int
    gdi32.CreateCompatibleDC.argtypes = [ctypes.c_void_p]
    gdi32.CreateCompatibleDC.restype = ctypes.c_void_p
    gdi32.CreateCompatibleBitmap.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int]
    gdi32.CreateCompatibleBitmap.restype = ctypes.c_void_p
    gdi32.SelectObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    gdi32.SelectObject.restype = ctypes.c_void_p
    gdi32.DeleteObject.argtypes = [ctypes.c_void_p]
    gdi32.DeleteObject.restype = ctypes.c_int
    gdi32.DeleteDC.argtypes = [ctypes.c_void_p]
    gdi32.DeleteDC.restype = ctypes.c_int
    gdi32.GetDIBits.argtypes = [
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_uint,
        ctypes.c_uint,
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_uint,
    ]
    gdi32.GetDIBits.restype = ctypes.c_int

    hwnd = native_window_handle(window)
    left, top, right, bottom = window_bounds(window)
    width = max(1, right - left)
    height = max(1, bottom - top)

    window_dc = user32.GetWindowDC(hwnd)
    if not window_dc:
        raise RuntimeError(f"GetWindowDC failed for hwnd={hwnd}")
    memory_dc = gdi32.CreateCompatibleDC(window_dc)
    if not memory_dc:
        user32.ReleaseDC(hwnd, window_dc)
        raise RuntimeError(f"CreateCompatibleDC failed for hwnd={hwnd}")
    bitmap = gdi32.CreateCompatibleBitmap(window_dc, width, height)
    if not bitmap:
        gdi32.DeleteDC(memory_dc)
        user32.ReleaseDC(hwnd, window_dc)
        raise RuntimeError(f"CreateCompatibleBitmap failed for hwnd={hwnd}, size=({width},{height})")

    old_object = gdi32.SelectObject(memory_dc, bitmap)
    try:
        render_ok = user32.PrintWindow(hwnd, memory_dc, PW_RENDERFULLCONTENT)
        if not render_ok:
            render_ok = user32.PrintWindow(hwnd, memory_dc, 0)
        if not render_ok:
            raise RuntimeError(f"PrintWindow failed for hwnd={hwnd}")

        bitmap_info = BITMAPINFO()
        bitmap_info.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        bitmap_info.bmiHeader.biWidth = width
        bitmap_info.bmiHeader.biHeight = -height
        bitmap_info.bmiHeader.biPlanes = 1
        bitmap_info.bmiHeader.biBitCount = 32
        bitmap_info.bmiHeader.biCompression = BI_RGB

        buffer = ctypes.create_string_buffer(width * height * 4)
        scan_lines = gdi32.GetDIBits(memory_dc, bitmap, 0, height, buffer, ctypes.byref(bitmap_info), 0)
        if scan_lines != height:
            raise RuntimeError(f"GetDIBits failed for hwnd={hwnd}, expected={height}, actual={scan_lines}")

        return Image.frombuffer("RGBA", (width, height), buffer, "raw", "BGRA", 0, 1).convert("RGB")
    finally:
        gdi32.SelectObject(memory_dc, old_object)
        gdi32.DeleteObject(bitmap)
        gdi32.DeleteDC(memory_dc)
        user32.ReleaseDC(hwnd, window_dc)


def native_window_handle(window: object) -> int:
    handle = safe_int_attr(window, "NativeWindowHandle")
    if handle is None or handle <= 0:
        raise RuntimeError("target window does not expose NativeWindowHandle")
    return handle


def window_bounds(window: object) -> tuple[int, int, int, int]:
    rectangle = getattr(window, "BoundingRectangle", None)
    if rectangle is None:
        raise RuntimeError("target window does not expose BoundingRectangle")
    return (int(rectangle.left), int(rectangle.top), int(rectangle.right), int(rectangle.bottom))
