"""AI Photo Studio editing engine - public API."""
import time
from . import imageio, quality
from .analysis import analyze
from .pipeline import process, reference_stats
from .styles import build_params, preset_list, PRESETS, ADJUSTABLE

ENGINE_VERSION = "1.0.0"


def inspect_bytes(data: bytes) -> dict:
    """Analysis + culling info without editing (used on upload)."""
    rgb, meta = imageio.load(data)
    a = analyze(rgb)
    q = quality.assess(a)
    return {"analysis": a, "quality": q, "hash": quality.dhash(rgb), "format": meta["format"],
            "bits": meta["bits"], "before_preview": imageio.preview_jpeg(rgb),
            "thumb": imageio.preview_jpeg(rgb, 480, 80)}


def edit_bytes(data: bytes, params: dict, analysis: dict | None = None) -> dict:
    t0 = time.time()
    rgb, meta = imageio.load(data)
    a = analysis or analyze(rgb)
    out, report = process(rgb, params, a)
    encoded = imageio.save(out, meta)
    report["seconds"] = round(time.time() - t0, 2)
    report["engine"] = ENGINE_VERSION
    return {"output": encoded, "after_preview": imageio.preview_jpeg(out),
            "thumb": imageio.preview_jpeg(out, 480, 80), "report": report, "format": meta["format"]}


def reference_from_bytes(data: bytes) -> dict:
    rgb, _ = imageio.load(data)
    return reference_stats(rgb)
