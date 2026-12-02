"""Per-image analysis: what is in this photo and what does it need?

Runs on a small proxy (max 1024 px) so analysing thousands of photos is cheap.
"""
import os
import numpy as np
import cv2

from .color import srgb_to_linear, luminance, rgb_to_lab

PROXY = 1024
_YUNET_PATH = os.path.join(os.path.dirname(__file__), "models", "face_detection_yunet.onnx")
_yunet = None


def make_proxy(rgb: np.ndarray, size: int = PROXY) -> np.ndarray:
    h, w = rgb.shape[:2]
    s = size / max(h, w)
    if s >= 1:
        return rgb.copy()
    return cv2.resize(rgb, (max(1, int(w * s)), max(1, int(h * s))), interpolation=cv2.INTER_AREA)


def _detect_faces_yunet(proxy_rgb):
    """Neural face detection (OpenCV YuNet) when the model file is installed."""
    global _yunet
    if _yunet is False or not os.path.exists(_YUNET_PATH):
        return None
    h, w = proxy_rgb.shape[:2]
    try:
        if _yunet is None:
            _yunet = cv2.FaceDetectorYN.create(_YUNET_PATH, "", (w, h), 0.7, 0.3, 50)
        _yunet.setInputSize((w, h))
        bgr = cv2.cvtColor((proxy_rgb * 255).astype(np.uint8), cv2.COLOR_RGB2BGR)
        _, faces = _yunet.detect(bgr)
    except Exception:  # noqa: BLE001 - a bad/missing model must never break editing
        _yunet = False
        return None
    boxes = []
    if faces is not None:
        for f in faces:
            x, y, bw, bh = [int(v) for v in f[:4]]
            boxes.append((max(0, x), max(0, y), bw, bh))
    return boxes


def skin_mask(rgb: np.ndarray) -> np.ndarray:
    """Soft skin-likelihood mask (0..1) from YCrCb chroma - works across skin tones,
    because skin chroma clusters tightly regardless of how dark or light the skin is."""
    u8 = (np.clip(rgb, 0, 1) * 255).astype(np.uint8)
    ycc = cv2.cvtColor(u8, cv2.COLOR_RGB2YCrCb).astype(np.float32)
    y, cr, cb = ycc[..., 0], ycc[..., 1], ycc[..., 2]
    # Gaussian likelihood around the skin chroma cluster
    d = ((cr - 152.0) / 13.0) ** 2 + ((cb - 109.0) / 14.0) ** 2
    m = np.exp(-0.5 * d)
    m *= (y > 35) & (y < 245)
    # skin is smooth: suppress heavily textured skin-coloured regions (fur, wood, sand)
    g = y / 255.0
    mu = cv2.blur(g, (7, 7))
    sd = np.sqrt(np.maximum(cv2.blur(g * g, (7, 7)) - mu * mu, 0))
    m *= np.clip(1.0 - (sd - 0.03) / 0.05, 0, 1)
    m = cv2.GaussianBlur(m.astype(np.float32), (0, 0), max(1.0, rgb.shape[1] / 300))
    return np.clip(m, 0, 1)


def analyze(rgb: np.ndarray) -> dict:
    """rgb: float32 sRGB [0,1] full image. Returns measurements used by the pipeline."""
    proxy = make_proxy(rgb)
    lin = srgb_to_linear(proxy)
    Y = luminance(lin)
    lab = rgb_to_lab(proxy)
    L = lab[..., 0] / 100.0

    # --- exposure / tonal distribution (in perceptual lightness)
    p = np.percentile(L, [0.5, 2, 10, 50, 90, 98, 99.5])
    clipped_hi = float(np.mean(proxy.max(axis=2) >= 0.995))
    clipped_lo = float(np.mean(proxy.max(axis=2) <= 0.005))

    # --- colour cast estimate (Shades-of-Gray, p=6) in linear light, ignoring clipped pixels
    valid = (proxy.max(axis=2) < 0.98) & (Y > 0.01)
    if valid.sum() < 100:
        valid = np.ones_like(valid)
    px = lin[valid]
    sog = np.power(np.mean(np.power(px, 6), axis=0), 1 / 6) + 1e-6
    sog = sog / sog[1]
    # Grey-pixel estimate: the least chromatic, well-exposed pixels reveal the illuminant
    # far better than scene averages (an orange table must not make a white cup blue).
    Lv, Cv = L[valid], np.hypot(lab[..., 1][valid], lab[..., 2][valid])
    cand = (Lv > 0.3) & (Lv < 0.97)
    gray_w = 0.0
    illum = sog
    if cand.sum() > 200:
        thr = np.percentile(Cv[cand], 8)
        sel = cand & (Cv <= thr)
        gp = px[sel].mean(axis=0) + 1e-6
        gp = gp / gp[1]
        # trust grey pixels only if they are genuinely near-neutral-ish (C < 25)
        gray_w = float(np.clip((25 - thr) / 15, 0, 1)) * 0.8
        illum = np.exp(gray_w * np.log(gp) + (1 - gray_w) * np.log(sog))
    cast_ab = (float(np.mean(lab[..., 1][valid])), float(np.mean(lab[..., 2][valid])))

    # --- faces & skin
    faces = _detect_faces_yunet(proxy)
    sk = skin_mask(proxy)
    face_mask = None
    if faces:
        face_mask = np.zeros(L.shape, np.float32)
        for (x, y, w, h) in faces:
            face_mask[y:y + h, x:x + w] = 1.0
        sk = sk * np.maximum(face_mask, 0.35)
    skin_frac = float(np.mean(sk > 0.5))
    skin_L = float(np.average(L, weights=sk + 1e-6)) if skin_frac > 0.01 else None

    # --- noise: Immerkaer estimator on a full-resolution centre crop (true pixel noise),
    #     median-based so edges and texture do not count as noise.
    H, W = rgb.shape[:2]
    cy, cx, r = H // 2, W // 2, 512
    crop = rgb[max(0, cy - r):cy + r, max(0, cx - r):cx + r]
    g8 = cv2.cvtColor((crop * 255).astype(np.uint8), cv2.COLOR_RGB2GRAY).astype(np.float32)
    k = np.array([[1, -2, 1], [-2, 4, -2], [1, -2, 1]], np.float32)
    resp = np.abs(cv2.filter2D(g8, -1, k))[1:-1, 1:-1]
    noise_full = float(np.median(resp) * 1.4826 / 6.0 * 1.35)  # 1.35: calibrated on synthetic ISO noise

    # --- sharpness: Laplacian energy relative to local contrast (exposure-independent),
    #     measured per tile; the subject is normally the sharpest textured region.
    gray = cv2.cvtColor((proxy * 255).astype(np.uint8), cv2.COLOR_RGB2GRAY).astype(np.float32) / 255.0
    lap = cv2.Laplacian(gray, cv2.CV_32F, ksize=3)
    sharp_global = float(lap.var() / (gray.var() + 1e-4) * 100)
    gh, gw = gray.shape
    tiles = []
    for ty in range(6):
        for tx in range(6):
            sl = (slice(ty * gh // 6, (ty + 1) * gh // 6), slice(tx * gw // 6, (tx + 1) * gw // 6))
            sd = gray[sl].std()
            if sd > 0.03:
                tiles.append(lap[sl].var() / (sd * sd) * 100)
    sharp_peak = float(np.percentile(tiles, 90)) if tiles else sharp_global

    sat = proxy.max(axis=2) - proxy.min(axis=2)
    return {
        "width": int(rgb.shape[1]), "height": int(rgb.shape[0]),
        "L_percentiles": [float(v) for v in p],
        "median_L": float(p[3]),
        "clipped_highlights": clipped_hi, "clipped_shadows": clipped_lo,
        "illuminant": [float(v) for v in illum], "wb_confidence": round(gray_w, 2),
        "cast_ab": cast_ab,
        "faces": len(faces) if faces else 0,
        "face_detector": "yunet" if faces is not None else "skin-chroma",
        "skin_fraction": skin_frac, "skin_L": skin_L,
        "noise_sigma": float(noise_full),
        "sharpness": sharp_global, "sharpness_peak": sharp_peak,
        "saturation_mean": float(sat.mean()),
    }
