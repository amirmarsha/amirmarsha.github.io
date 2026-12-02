"""Color-space helpers. All engine math runs in float32, sRGB values in [0, 1]."""
import numpy as np
import cv2


_N = 1 << 20   # 1M-entry lookup tables: exact to well below 16-bit precision, ~5x faster than pow()
_g = np.linspace(0, 1, _N, dtype=np.float64)
_TO_LIN = np.where(_g <= 0.04045, _g / 12.92, ((_g + 0.055) / 1.055) ** 2.4).astype(np.float32)
_TO_SRGB = np.where(_g <= 0.0031308, _g * 12.92, 1.055 * np.power(_g, 1 / 2.4) - 0.055).astype(np.float32)
del _g


def _lut(x, table):
    idx = np.clip(x, 0.0, 1.0)
    idx *= (_N - 1)
    return table[(idx + 0.5).astype(np.uint32)]


def srgb_to_linear(x: np.ndarray) -> np.ndarray:
    return _lut(np.asarray(x, np.float32), _TO_LIN)


def linear_to_srgb(x: np.ndarray) -> np.ndarray:
    return _lut(np.asarray(x, np.float32), _TO_SRGB)


def luminance(rgb_lin: np.ndarray) -> np.ndarray:
    """Rec.709 relative luminance of a linear RGB image."""
    return (0.2126 * rgb_lin[..., 0] + 0.7152 * rgb_lin[..., 1] + 0.0722 * rgb_lin[..., 2]).astype(np.float32)


def rgb_to_lab(rgb: np.ndarray) -> np.ndarray:
    """sRGB float [0,1] -> CIE Lab (L 0..100). OpenCV applies the sRGB gamma internally."""
    return cv2.cvtColor(np.ascontiguousarray(np.clip(rgb, 0, 1), dtype=np.float32), cv2.COLOR_RGB2Lab)


def lab_to_rgb(lab: np.ndarray) -> np.ndarray:
    return np.clip(cv2.cvtColor(np.ascontiguousarray(lab, dtype=np.float32), cv2.COLOR_Lab2RGB), 0, 1)


def smoothstep(e0, e1, x):
    t = np.clip((x - e0) / (e1 - e0), 0.0, 1.0)
    return t * t * (3 - 2 * t)
