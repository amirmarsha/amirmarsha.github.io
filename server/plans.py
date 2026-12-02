"""Subscription plans: quotas, storage, retention and processing priority."""
import os

GB = 1024 ** 3
# per-photographer storage cap for the beta; lower it to fit a fixed disk (e.g. Oracle Always Free 200GB total)
BETA_STORAGE_GB = int(os.environ.get("APS_BETA_STORAGE_GB", "40"))

PLANS = {
    # Founding launch program: every capability of the platform, free, no card, no commitment.
    # BETA testing program: every capability, full-quality engine, free, no card, no commitment.
    # beta_quota = photos for the WHOLE beta period (not monthly).
    "launch": {"name_he": "BETA · גישה מלאה", "name_en": "BETA · Full access", "price_usd": 0,
               "beta_quota": 1000, "images_per_month": 1000, "storage_bytes": BETA_STORAGE_GB * GB, "retention_days": 120,
               "max_project_images": 1000, "priority": 1, "custom_styles": 20, "reference_styles": True,
               "features_he": ["עד 1,000 תמונות לכל תקופת הבטא", "מנוע העריכה המלא, באיכות המקור, בלי סימן מים",
                               "כל 10 הסגנונות + סגנונות אישיים ולמידה מתמונת דוגמה", "העלאת תיקיות שלמות ועיבוד ברצף",
                               "השוואת לפני/אחרי, עריכה חוזרת והורדה מלאה", f"{BETA_STORAGE_GB}GB אחסון מוצפן וקבוע"],
               "features_en": ["Up to 1,000 photos for the whole beta", "The full editing engine, original quality, no watermark",
                               "All 10 styles + personal styles and learning from a reference", "Whole-folder upload and batch processing",
                               "Before/after, re-editing and full-quality download", f"{BETA_STORAGE_GB}GB encrypted, permanent storage"]},
    "free": {"name_he": "התנסות", "name_en": "Free Trial", "price_usd": 0,
             "images_per_month": 100, "storage_bytes": 2 * GB, "retention_days": 7,
             "max_project_images": 100, "priority": 5, "custom_styles": 1, "reference_styles": False,
             "features_he": ["100 תמונות בחודש", "2GB אחסון", "כל 10 הסגנונות", "שמירה ל־7 ימים"],
             "features_en": ["100 photos / month", "2GB storage", "All 10 styles", "7-day retention"]},
    "starter": {"name_he": "צלם מתחיל", "name_en": "Starter", "price_usd": 19,
                "images_per_month": 2000, "storage_bytes": 50 * GB, "retention_days": 30,
                "max_project_images": 1500, "priority": 4, "custom_styles": 3, "reference_styles": True,
                "features_he": ["2,000 תמונות בחודש", "50GB אחסון", "3 סגנונות אישיים", "שמירה ל־30 יום"],
                "features_en": ["2,000 photos / month", "50GB storage", "3 personal styles", "30-day retention"]},
    "pro": {"name_he": "צלם מקצועי", "name_en": "Professional", "price_usd": 49,
            "images_per_month": 10000, "storage_bytes": 250 * GB, "retention_days": 90,
            "max_project_images": 5000, "priority": 3, "custom_styles": 20, "reference_styles": True,
            "features_he": ["10,000 תמונות בחודש", "250GB אחסון", "20 סגנונות אישיים + למידה מתמונת דוגמה",
                            "עדיפות בעיבוד", "שמירה ל־90 יום"],
            "features_en": ["10,000 photos / month", "250GB storage", "20 personal styles + learn from a reference",
                            "Priority processing", "90-day retention"]},
    "studio": {"name_he": "סטודיו", "name_en": "Studio", "price_usd": 129,
               "images_per_month": 40000, "storage_bytes": 1024 * GB, "retention_days": 180,
               "max_project_images": 20000, "priority": 2, "custom_styles": 100, "reference_styles": True,
               "features_he": ["40,000 תמונות בחודש", "1TB אחסון", "סגנונות ללא הגבלה מעשית",
                               "העדיפות הגבוהה ביותר", "שמירה ל־180 יום"],
               "features_en": ["40,000 photos / month", "1TB storage", "Practically unlimited styles",
                               "Highest priority", "180-day retention"]},
}
ORDER = ["free", "starter", "pro", "studio"]      # paid tiers - kept for later, not offered now


def public_plans(paid_enabled: bool = False):
    keys = ["launch"] + (ORDER if paid_enabled else [])
    return [{"key": k, **PLANS[k]} for k in keys]
