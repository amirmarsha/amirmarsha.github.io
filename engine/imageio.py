"""Loading and saving that preserves resolution, bit depth, ICC profile, EXIF and alpha."""
import io
import numpy as np
import cv2
from PIL import Image, ImageOps

Image.MAX_IMAGE_PIXELS = 200_000_000  # allow very large files, still guards against bombs

SUPPORTED = {"JPEG": ".jpg", "PNG": ".png", "TIFF": ".tif", "WEBP": ".webp"}


def load(data: bytes):
    """Returns (rgb float32 [0,1], meta)."""
    im = Image.open(io.BytesIO(data))
    fmt = im.format or "JPEG"
    if fmt not in SUPPORTED:
        raise ValueError(f"unsupported format {fmt}")
    meta = {"format": fmt, "icc": im.info.get("icc_profile"), "exif": None, "bits": 8, "alpha": None,
            "dpi": im.info.get("dpi")}
    exif = im.getexif()
    sixteen = im.mode in ("I;16", "I;16B", "I", "RGB;16") or (fmt in ("PNG", "TIFF") and im.mode in ("I;16",))
    if fmt in ("PNG", "TIFF"):
        # 16-bit colour images: Pillow cannot hold 16-bit RGB, so decode with OpenCV.
        arr = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_UNCHANGED | cv2.IMREAD_ANYDEPTH)
        if arr is not None and arr.dtype == np.uint16 and arr.ndim == 3:
            meta["bits"] = 16
            if arr.shape[2] == 4:
                meta["alpha"] = arr[..., 3].copy()
                arr = arr[..., :3]
            rgb = cv2.cvtColor(arr, cv2.COLOR_BGR2RGB).astype(np.float32) / 65535.0
            if exif:
                exif[0x0112] = 1
                meta["exif"] = exif.tobytes()
            return rgb, meta
    im = ImageOps.exif_transpose(im)   # bake orientation into pixels
    if exif:
        exif[0x0112] = 1                # ...and reset the orientation tag
        meta["exif"] = exif.tobytes()
    if sixteen:
        im = im.convert("I")
        g = np.asarray(im, np.float32) / 65535.0
        rgb = np.repeat(g[..., None], 3, 2)
        meta["bits"] = 16
        meta["grayscale"] = True
        return rgb, meta
    if im.mode in ("RGBA", "LA", "PA") or (im.mode == "P" and "transparency" in im.info):
        im = im.convert("RGBA")
        meta["alpha"] = np.asarray(im)[..., 3].copy()
    if im.mode in ("L",):
        meta["grayscale"] = True
    im = im.convert("RGB")
    rgb = np.asarray(im, np.float32) / 255.0
    return rgb, meta


def save(rgb: np.ndarray, meta: dict, quality: int = 95) -> bytes:
    fmt = meta["format"]
    rgb = np.clip(rgb, 0, 1)
    if meta.get("bits") == 16 and fmt in ("PNG", "TIFF") and not meta.get("grayscale"):
        arr = cv2.cvtColor((rgb * 65535 + 0.5).astype(np.uint16), cv2.COLOR_RGB2BGR)
        if meta.get("alpha") is not None:
            arr = np.dstack([arr, meta["alpha"]])
        ok, buf = cv2.imencode(".png" if fmt == "PNG" else ".tif", arr)
        if not ok:
            raise RuntimeError("encode failed")
        return buf.tobytes()
    u8 = (rgb * 255 + 0.5).astype(np.uint8)
    if meta.get("grayscale"):
        im = Image.fromarray(cv2.cvtColor(u8, cv2.COLOR_RGB2GRAY), "L")
    else:
        im = Image.fromarray(u8, "RGB")
    if meta.get("alpha") is not None and fmt in ("PNG", "TIFF", "WEBP"):
        a = meta["alpha"]
        if a.dtype != np.uint8:
            a = (a / 257).astype(np.uint8)
        im = im.convert("RGBA")
        im.putalpha(Image.fromarray(a, "L"))
    kw = {}
    if meta.get("icc"):
        kw["icc_profile"] = meta["icc"]
    if meta.get("exif"):
        kw["exif"] = meta["exif"]
    if meta.get("dpi"):
        kw["dpi"] = meta["dpi"]
    out = io.BytesIO()
    if fmt == "JPEG":
        im.save(out, "JPEG", quality=quality, subsampling=0, optimize=True, **kw)
    elif fmt == "PNG":
        im.save(out, "PNG", optimize=False, compress_level=6, **kw)
    elif fmt == "TIFF":
        im.save(out, "TIFF", compression="tiff_lzw", **kw)
    elif fmt == "WEBP":
        im.save(out, "WEBP", quality=quality, method=4, **kw)
    return out.getvalue()


def preview_jpeg(rgb: np.ndarray, max_side: int = 1600, quality: int = 85) -> bytes:
    h, w = rgb.shape[:2]
    s = min(1.0, max_side / max(h, w))
    small = cv2.resize(rgb, (int(w * s), int(h * s)), interpolation=cv2.INTER_AREA) if s < 1 else rgb
    im = Image.fromarray((np.clip(small, 0, 1) * 255 + 0.5).astype(np.uint8), "RGB")
    out = io.BytesIO()
    im.save(out, "JPEG", quality=quality, optimize=True)
    return out.getvalue()
