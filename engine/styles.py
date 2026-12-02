"""Editing style presets.

A style does not apply a fixed filter. It sets the *targets and intensities* the
engine aims for; the engine then measures every photo and computes the
corrections needed to reach those targets for that specific photo.
"""
import copy

# Neutral baseline. Every preset is a set of overrides on top of this.
BASE = {
    "exposure_target": 0.45,   # target scene key (median sRGB lightness, 0..1)
    "skin_target": 0.62,       # target lightness of skin regions when found
    "exposure_bias": 0.0,      # extra EV after auto exposure
    "wb_strength": 0.75,       # how much of the detected color cast is removed
    "temperature": 0,          # -100 cool .. +100 warm (applied after auto WB)
    "tint": 0,                 # -100 green .. +100 magenta
    "contrast": 10,            # -100..100 global S-curve
    "highlights": -30,         # -100 recover .. +100 boost
    "shadows": 20,             # -100 deepen .. +100 lift
    "whites": 0,
    "blacks": 0,
    "clarity": 15,             # 0..100 local contrast (CLAHE on lightness)
    "vibrance": 15,            # -100..100 smart saturation (protects saturated + skin)
    "saturation": 0,           # -100..100 uniform saturation
    "skin_protect": 0.8,       # 0..1 how strongly skin tones are protected/refined
    "sharpen": 30,             # 0..100 edge-aware sharpening
    "denoise": 50,             # 0..100 multiplier on the auto-measured noise
    "auto_levels": 0.6,        # 0..1 black/white point normalisation
    "fade": 0,                 # 0..100 lifted blacks (film look)
    "split_shadow_hue": 0, "split_shadow_sat": 0,       # degrees / 0..100
    "split_highlight_hue": 0, "split_highlight_sat": 0,
    "reference": None,         # optional learned colour statistics of a reference photo
    "reference_strength": 0.0,
}

PRESETS = {
    "wedding": {
        "name_he": "חתונות", "name_en": "Wedding",
        "desc_he": "בהיר, אוורירי ונקי, גווני עור חמימים וטבעיים, שמלה לבנה בלי שריפה",
        "desc_en": "Bright, airy and clean, warm natural skin, white dress without clipping",
        "params": {"exposure_target": 0.52, "skin_target": 0.66, "temperature": 8, "contrast": 4,
                   "highlights": -45, "shadows": 30, "clarity": 8, "vibrance": 10, "saturation": -4,
                   "sharpen": 22, "fade": 4, "split_highlight_hue": 45, "split_highlight_sat": 6},
    },
    "events": {
        "name_he": "אירועים", "name_en": "Events",
        "desc_he": "תיקון תאורת אולם מעורבת, הצלת צללים, צבעים חיים ועור טבעי",
        "desc_en": "Fixes mixed venue lighting, recovers shadows, lively colour, natural skin",
        "params": {"exposure_target": 0.47, "wb_strength": 0.9, "contrast": 12, "highlights": -40,
                   "shadows": 40, "clarity": 18, "vibrance": 18, "denoise": 75, "sharpen": 28},
    },
    "portrait": {
        "name_he": "פורטרט", "name_en": "Portrait",
        "desc_he": "מדידה לפי הפנים, עור רך וטבעי, חדות בעיניים ובפרטים",
        "desc_en": "Face-metered exposure, soft natural skin, crisp detail",
        "params": {"exposure_target": 0.46, "skin_target": 0.63, "temperature": 4, "contrast": 10,
                   "clarity": 6, "vibrance": 8, "skin_protect": 1.0, "sharpen": 26, "denoise": 60},
    },
    "fashion": {
        "name_he": "אופנה", "name_en": "Fashion",
        "desc_he": "קונטרסט נקי, צבעים מדויקים, טקסטורה חדה ומראה של מגזין",
        "desc_en": "Clean contrast, accurate colour, crisp texture, editorial feel",
        "params": {"exposure_target": 0.47, "wb_strength": 0.9, "contrast": 22, "highlights": -25,
                   "shadows": 10, "clarity": 22, "vibrance": 12, "sharpen": 40, "auto_levels": 0.8},
    },
    "newborn": {
        "name_he": "ניו בורן", "name_en": "Newborn",
        "desc_he": "רך, חמים ועדין, עור חלק בלי אדמומיות, קונטרסט נמוך",
        "desc_en": "Soft, warm and gentle, even skin without redness, low contrast",
        "params": {"exposure_target": 0.55, "skin_target": 0.68, "temperature": 10, "tint": -4,
                   "contrast": -6, "highlights": -35, "shadows": 25, "clarity": 0, "vibrance": -5,
                   "saturation": -8, "skin_protect": 1.0, "sharpen": 12, "denoise": 80, "fade": 6},
    },
    "family": {
        "name_he": "משפחה", "name_en": "Family",
        "desc_he": "טבעי, חמים ושמח, צבעים נעימים ועור אמיתי",
        "desc_en": "Natural, warm and cheerful colour with true skin tones",
        "params": {"exposure_target": 0.49, "temperature": 6, "contrast": 10, "shadows": 25,
                   "clarity": 12, "vibrance": 16, "sharpen": 26},
    },
    "real_estate": {
        "name_he": "נדל\"ן", "name_en": "Real Estate",
        "desc_he": "חלל בהיר ומואר, לבן נקי בלי גוון, פרטים חדים מהחלון ועד הפינה",
        "desc_en": "Bright, open spaces, neutral whites, detail from windows to corners",
        "params": {"exposure_target": 0.55, "wb_strength": 1.0, "contrast": 8, "highlights": -70,
                   "shadows": 60, "clarity": 30, "vibrance": 10, "sharpen": 35, "auto_levels": 0.9},
    },
    "nature": {
        "name_he": "טבע", "name_en": "Nature",
        "desc_he": "שמיים עשירים, ירוקים חיים, טווח דינמי רחב ופרטים חדים",
        "desc_en": "Rich skies, lively greens, wide dynamic range, crisp detail",
        "params": {"exposure_target": 0.45, "wb_strength": 0.5, "contrast": 16, "highlights": -55,
                   "shadows": 35, "clarity": 30, "vibrance": 30, "saturation": 4, "sharpen": 38},
    },
    "commercial": {
        "name_he": "מסחרי", "name_en": "Commercial",
        "desc_he": "צבע נאמן למוצר, לבן ניטרלי, חדות גבוהה וניקיון מלא",
        "desc_en": "Product-true colour, neutral white, high sharpness, clean finish",
        "params": {"exposure_target": 0.50, "wb_strength": 1.0, "contrast": 14, "highlights": -30,
                   "shadows": 20, "clarity": 20, "vibrance": 6, "sharpen": 42, "denoise": 70,
                   "auto_levels": 0.9},
    },
    "cinematic": {
        "name_he": "קולנועי", "name_en": "Cinematic",
        "desc_he": "צללים כחלחלים, עור כתום־חמים, שחורים רכים ומראה של סרט",
        "desc_en": "Teal shadows, warm skin, soft blacks, a film look",
        "params": {"exposure_target": 0.40, "skin_target": 0.58, "contrast": 20, "highlights": -40,
                   "shadows": 5, "clarity": 18, "vibrance": 5, "saturation": -10, "sharpen": 24,
                   "fade": 10, "split_shadow_hue": 200, "split_shadow_sat": 22,
                   "split_highlight_hue": 38, "split_highlight_sat": 16},
    },
}

# Per-image manual adjustments a photographer can layer on top of the auto edit.
ADJUSTABLE = {
    "exposure_bias": (-3.0, 3.0), "temperature": (-100, 100), "tint": (-100, 100),
    "contrast": (-100, 100), "highlights": (-100, 100), "shadows": (-100, 100),
    "clarity": (0, 100), "vibrance": (-100, 100), "saturation": (-100, 100),
    "sharpen": (0, 100), "denoise": (0, 100),
}
# These are *added* to the style value rather than replacing it.
ADDITIVE = {"exposure_bias", "temperature", "tint", "contrast", "highlights", "shadows",
            "vibrance", "saturation"}


def build_params(preset_key: str = "portrait", custom: dict | None = None, overrides: dict | None = None) -> dict:
    p = copy.deepcopy(BASE)
    preset = PRESETS.get(preset_key) or PRESETS["portrait"]
    p.update(preset["params"])
    if custom:
        for k, v in custom.items():
            if k in BASE:
                p[k] = v
    if overrides:
        for k, v in overrides.items():
            if k not in ADJUSTABLE or v is None:
                continue
            lo, hi = ADJUSTABLE[k]
            v = float(v)
            if k in ADDITIVE:
                p[k] = max(lo * 2, min(hi * 2, p[k] + v)) if k != "exposure_bias" else max(lo, min(hi, p[k] + v))
            else:
                p[k] = max(lo, min(hi, v))
    return p


def preset_list():
    return [{"key": k, "name_he": v["name_he"], "name_en": v["name_en"],
             "desc_he": v["desc_he"], "desc_en": v["desc_en"]} for k, v in PRESETS.items()]
