"""The editing pipeline.

Every correction is *computed from the measurements of the photo itself* (see
analysis.py) and steered by the style's targets (styles.py). Order of operations
follows a raw-developer workflow:

  linear light : white balance -> exposure -> highlight shoulder
  Lab          : denoise -> levels -> shadows -> contrast -> clarity
                 -> colour (vibrance, skin, split-tone, reference look) -> fade
                 -> edge-aware sharpening
"""
import math
import numpy as np
import cv2

from .color import srgb_to_linear, linear_to_srgb, luminance, rgb_to_lab, lab_to_rgb, smoothstep
from .analysis import analyze, make_proxy, skin_mask


def _lightness_to_Y(L):
    """CIE L* (0..1) -> relative luminance Y."""
    L100 = L * 100
    return ((L100 + 16) / 116) ** 3 if L100 > 8 else L100 / 903.3


def _resize_to(mask, shape):
    return cv2.resize(mask, (shape[1], shape[0]), interpolation=cv2.INTER_LINEAR)


def _shoulder(x, knee):
    """Smooth highlight roll-off: identity below knee, asymptotic to 1 above it."""
    k = knee
    over = np.maximum(x - k, 0)
    return np.where(x <= k, x, k + (1 - k) * np.tanh(over / (1 - k)))


def _s_curve(L, pivot, g):
    pivot = float(np.clip(pivot, 0.2, 0.8))
    lo = pivot * np.power(np.clip(L / pivot, 0, 1), g)
    hi = 1 - (1 - pivot) * np.power(np.clip((1 - L) / (1 - pivot), 0, 1), g)
    return np.where(L < pivot, lo, hi)


def process(rgb: np.ndarray, params: dict, analysis: dict | None = None):
    """rgb: float32 sRGB [0,1] HxWx3. Returns (edited_rgb, report)."""
    a = analysis or analyze(rgb)
    rep = {}
    H, W = rgb.shape[:2]
    size_factor = max(H, W) / 1024.0

    # ------------------------------------------------------------------ linear light
    lin = srgb_to_linear(rgb)

    # White balance: remove (part of) the measured illuminant cast.
    illum = np.array(a["illuminant"], np.float32)
    gains = 1.0 / illum
    strength = float(params["wb_strength"])
    # Without neutral reference pixels the "cast" is usually the real colour of the scene
    # (wood, sunset, foliage) - correct it only lightly.
    strength *= 0.35 + 0.65 * float(a.get("wb_confidence", 1.0))
    cast_ratio = float(gains.max() / gains.min())
    if cast_ratio > 1.6:      # very strong casts are often intentional (sunset, stage light)
        strength *= 0.55
    gains = np.power(gains, strength)
    t = params["temperature"] / 100.0
    gains[0] *= 1 + 0.16 * t
    gains[2] *= 1 - 0.16 * t
    gains[1] *= 1 - 0.10 * (params["tint"] / 100.0)
    # keep overall brightness: normalise gains by their luminance weight
    gains /= (0.2126 * gains[0] + 0.7152 * gains[1] + 0.0722 * gains[2])
    gains = np.clip(gains, 0.5, 2.0)
    # protect (near-)clipped pixels: pure white must stay white, not turn cyan or pink
    clip_w = smoothstep(0.93, 0.995, rgb.max(axis=2))[..., None]
    lin *= gains * (1 - clip_w) + clip_w * (gains.mean())
    rep["white_balance_gains"] = [round(float(g), 3) for g in gains]

    # Exposure: meter the scene (and skin, when present) on the proxy after WB.
    plin = srgb_to_linear(make_proxy(rgb)) * gains
    Y = luminance(plin)
    Yc = Y[(Y > 0.002) & (Y < 0.98)]
    if Yc.size < 50:
        Yc = Y.ravel()
    key = 0.5 * float(np.median(Yc)) + 0.5 * float(np.exp(np.mean(np.log(Yc + 1e-4))))
    ev_scene = math.log2(_lightness_to_Y(params["exposure_target"]) / max(key, 1e-4))
    ev = ev_scene
    if a.get("skin_L") is not None and (a["faces"] or 0.015 < a["skin_fraction"] < 0.45):
        sk = skin_mask(make_proxy(rgb))
        skin_Y = float(np.average(Y, weights=sk + 1e-6))
        ev_skin = math.log2(_lightness_to_Y(params["skin_target"]) / max(skin_Y, 1e-4))
        wskin = 0.65 if a["faces"] else 0.5
        ev = wskin * ev_skin + (1 - wskin) * ev_scene
        rep["metering"] = "skin-weighted"
    else:
        rep["metering"] = "scene"
    ev *= 0.85                       # never chase the target 100% - keeps the photo's mood
    ev = float(np.clip(ev, -1.5, 2.5)) + float(params["exposure_bias"])
    lin *= 2.0 ** ev
    rep["exposure_ev"] = round(ev, 2)

    # Highlight shoulder (hue-preserving: scale RGB by the roll-off of the max channel).
    knee = float(np.clip(0.80 + 0.18 * params["highlights"] / 100.0, 0.5, 0.97))
    m = lin.max(axis=2, keepdims=True)
    m_new = _shoulder(m, knee)
    lin *= np.where(m > 1e-6, m_new / np.maximum(m, 1e-6), 1.0)
    rep["highlight_knee"] = round(knee, 2)

    srgb = linear_to_srgb(lin)
    del lin
    lab = rgb_to_lab(srgb)
    del srgb
    L = lab[..., 0] / 100.0
    A = lab[..., 1]
    B = lab[..., 2]

    skin_full = None
    if a["skin_fraction"] > 0.005:
        skin_full = _resize_to(skin_mask(make_proxy(rgb)), (H, W))
    skin_w = (skin_full * params["skin_protect"]) if skin_full is not None else 0.0

    # ------------------------------------------------------------------ denoise
    sigma = a["noise_sigma"] * (params["denoise"] / 50.0)
    rep["noise_sigma"] = round(a["noise_sigma"], 2)
    if sigma > 3.0:
        h = float(np.clip(sigma * 0.9, 2, 14))
        L8 = np.clip(L * 255 + 0.5, 0, 255).astype(np.uint8)
        den = cv2.fastNlMeansDenoising(L8, None, h=h, templateWindowSize=5, searchWindowSize=13)
        L = np.clip(L + (den.astype(np.float32) - L8.astype(np.float32)) / 255.0, 0, 1)
        cs = 1.0 + min(sigma, 10) * 0.25 * max(1, size_factor) ** 0.5
        A = cv2.GaussianBlur(A, (0, 0), cs)
        B = cv2.GaussianBlur(B, (0, 0), cs)
        rep["denoise_strength"] = round(h, 1)
    else:
        rep["denoise_strength"] = 0

    # ------------------------------------------------------------------ tone
    sample = L[::4, ::4] if L.size > 4_000_000 else L
    lo, med, hi = np.percentile(sample, [0.3, 50, 99.7])
    s = float(params["auto_levels"])
    bp = float(min(lo, 0.08)) * s
    wp = 1.0 - float(min(max(0.0, 1.0 - hi), 0.12)) * s
    if wp - bp > 0.5:
        L = np.clip((L - bp) / (wp - bp), 0, 1)
    rep["levels"] = [round(bp, 3), round(wp, 3)]

    sh = params["shadows"] / 100.0
    L = L + sh * 0.55 * L * (1 - L) ** 3 * 2.5
    bl = params["blacks"] / 100.0
    L = L + bl * 0.06 * (1 - L) ** 6
    wh = params["whites"] / 100.0
    L = L + wh * 0.06 * L ** 6
    L = np.clip(L, 0, 1)

    spread = float(np.percentile(sample, 97) - np.percentile(sample, 3))
    auto_c = 0.12 if spread < 0.55 else (0.05 if spread < 0.7 else 0.0)
    g = 1.0 + params["contrast"] / 100.0 * 0.6 + auto_c
    g = float(np.clip(g, 0.5, 1.8))
    L = _s_curve(L, float(np.median(sample)) * 0.5 + 0.25, g)
    rep["contrast_gamma"] = round(g, 2)

    # Clarity: large-radius local contrast, weighted to midtones, softened on skin.
    cl = params["clarity"] / 100.0
    if cl > 0.01:
        small = make_proxy(L[..., None].repeat(3, 2), 512)[..., 0]
        base = cv2.GaussianBlur(small, (0, 0), max(small.shape) / 40)
        base = _resize_to(base, (H, W))
        mid = 4 * L * (1 - L)
        amt = cl * 0.9 * mid * (1 - 0.6 * skin_w if skin_full is not None else 1)
        L = np.clip(L + amt * (L - base), 0, 1)

    # ------------------------------------------------------------------ colour
    C = np.sqrt(A * A + B * B)
    vib = params["vibrance"] / 100.0
    satf = 1 + params["saturation"] / 100.0
    vib_w = vib * np.clip(1 - C / 60.0, 0, 1)
    if skin_full is not None:
        vib_w = vib_w * (1 - 0.7 * skin_w)
    factor = np.clip((1 + vib_w) * satf, 0, 3)
    A *= factor
    B *= factor

    # Skin refinement: gently rotate skin hue toward a natural, healthy hue and
    # calm excess redness - only where the pixel is already skin-like.
    if skin_full is not None and params["skin_protect"] > 0:
        hue = np.arctan2(B, A)
        target = math.radians(55.0)
        dh = np.arctan2(np.sin(target - hue), np.cos(target - hue))
        near = np.abs(dh) < math.radians(35)
        rot = dh * skin_w * 0.30 * near
        C2 = np.sqrt(A * A + B * B)
        A = C2 * np.cos(hue + rot)
        B = C2 * np.sin(hue + rot)

    # Learned reference look (Reinhard colour transfer, partial strength).
    ref = params.get("reference")
    rs = float(params.get("reference_strength") or 0)
    if ref and rs > 0:
        for ch, key in ((A, "a"), (B, "b")):
            mu, sd = float(ch[::4, ::4].mean()), float(ch[::4, ::4].std()) + 1e-3
            ch[...] = ch + rs * (((ch - mu) / sd * ref[key + "_std"] + ref[key + "_mean"]) - ch)
        mu, sd = float(L[::4, ::4].mean()), float(L[::4, ::4].std()) + 1e-3
        L = np.clip(L + 0.5 * rs * (((L - mu) / sd * ref["L_std"] + ref["L_mean"]) - L), 0, 1)

    # Split toning
    for hue_k, sat_k, w in (("split_shadow_hue", "split_shadow_sat", (1 - L) ** 2),
                            ("split_highlight_hue", "split_highlight_sat", L ** 2)):
        sv = params[sat_k] / 100.0 * 22.0
        if sv > 0:
            hr = math.radians(params[hue_k])
            A += math.cos(hr) * sv * w
            B += math.sin(hr) * sv * w

    fade = params["fade"] / 100.0 * 0.12
    if fade > 0:
        L = fade + L * (1 - fade)

    # ------------------------------------------------------------------ sharpening
    sa = params["sharpen"] / 100.0
    if sa > 0.01:
        r = 0.8 * max(1.0, max(H, W) / 3000.0)
        blur = cv2.GaussianBlur(L, (0, 0), r)
        detail = L - blur
        noise_floor = 0.004 + a["noise_sigma"] / 255.0 * 1.5
        edge = smoothstep(noise_floor, noise_floor * 4, np.abs(cv2.GaussianBlur(detail, (0, 0), 1.0)) * 3)
        amt = sa * 1.3 * edge
        if skin_full is not None:
            amt = amt * (1 - 0.6 * skin_w)
        L = np.clip(L + amt * detail, 0, 1)

    lab[..., 0] = L * 100.0
    lab[..., 1] = A
    lab[..., 2] = B
    out = lab_to_rgb(lab)
    rep["faces"] = a["faces"]
    rep["skin_detected"] = skin_full is not None
    return out, rep


def reference_stats(rgb: np.ndarray) -> dict:
    """Colour statistics of a photographer's reference edit, used for a learned personal style."""
    lab = rgb_to_lab(make_proxy(rgb))
    L = lab[..., 0] / 100.0
    return {"L_mean": float(L.mean()), "L_std": float(L.std()),
            "a_mean": float(lab[..., 1].mean()), "a_std": float(lab[..., 1].std()),
            "b_mean": float(lab[..., 2].mean()), "b_std": float(lab[..., 2].std())}
