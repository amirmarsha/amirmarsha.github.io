"""Culling helpers: blur / low-quality detection and duplicate grouping."""
import numpy as np
import cv2

BLUR_THRESHOLD = 35.0      # 90th-pct tile Laplacian/contrast ratio (calibrated: gaussian sigma>=2px blur < 30)
SOFT_THRESHOLD = 90.0


def dhash(rgb: np.ndarray) -> str:
    """64-bit difference hash, robust to resizing, exposure and small edits."""
    g = cv2.cvtColor((np.clip(rgb, 0, 1) * 255).astype(np.uint8), cv2.COLOR_RGB2GRAY)
    small = cv2.resize(g, (9, 8), interpolation=cv2.INTER_AREA).astype(np.int16)
    bits = (small[:, 1:] > small[:, :-1]).flatten()
    return "%016x" % int("".join("1" if b else "0" for b in bits), 2)


def hamming(h1: str, h2: str) -> int:
    return bin(int(h1, 16) ^ int(h2, 16)).count("1")


def assess(analysis: dict) -> dict:
    """Return quality flags for one photo from its analysis."""
    flags = []
    peak = analysis["sharpness_peak"]
    if peak < BLUR_THRESHOLD:
        flags.append("blurry")
    elif peak < SOFT_THRESHOLD:
        flags.append("soft")
    if analysis["width"] * analysis["height"] < 2_000_000:
        flags.append("low_resolution")
    if analysis["clipped_highlights"] > 0.08:
        flags.append("overexposed")
    if analysis["median_L"] < 0.12 and analysis["clipped_shadows"] > 0.2:
        flags.append("underexposed")
    if analysis["noise_sigma"] > 8:
        flags.append("noisy")
    score = 100.0
    score -= 45 if "blurry" in flags else (15 if "soft" in flags else 0)
    score -= 10 if "low_resolution" in flags else 0
    score -= 10 if "overexposed" in flags else 0
    score -= 10 if "underexposed" in flags else 0
    score -= min(15, analysis["noise_sigma"])
    return {"flags": flags, "score": round(max(0.0, score), 1)}


def group_duplicates(items, threshold: int = 8):
    """items: list of (id, hash, score). Returns {id: best_id_of_group} for non-best members."""
    parent = {i[0]: i[0] for i in items}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for i in range(len(items)):
        for j in range(i + 1, len(items)):
            if items[i][1] and items[j][1] and hamming(items[i][1], items[j][1]) <= threshold:
                parent[find(items[i][0])] = find(items[j][0])
    groups = {}
    for it in items:
        groups.setdefault(find(it[0]), []).append(it)
    result = {}
    for members in groups.values():
        if len(members) < 2:
            continue
        best = max(members, key=lambda m: m[2])
        for m in members:
            if m[0] != best[0]:
                result[m[0]] = best[0]
    return result
