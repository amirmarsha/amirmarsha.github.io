"""Runtime configuration - everything is overridable with environment variables."""
import os

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.environ.get("APS_DATA_DIR", os.path.join(BASE_DIR, "data"))
DB_PATH = os.environ.get("APS_DB_PATH", os.path.join(DATA_DIR, "studio.db"))
STORAGE_DIR = os.environ.get("APS_STORAGE_DIR", os.path.join(DATA_DIR, "storage"))
MASTER_KEY_FILE = os.environ.get("APS_MASTER_KEY_FILE", os.path.join(DATA_DIR, "master.key"))
MASTER_KEY_HEX = os.environ.get("APS_MASTER_KEY")          # 64 hex chars; preferred in production

WORKERS = int(os.environ.get("APS_WORKERS", max(1, (os.cpu_count() or 2) - 0)))
EMBEDDED_WORKERS = os.environ.get("APS_EMBEDDED_WORKERS", "1") == "1"
MAX_UPLOAD_MB = int(os.environ.get("APS_MAX_UPLOAD_MB", "120"))
SECURE_COOKIES = os.environ.get("APS_SECURE_COOKIES", "0") == "1"   # set 1 behind HTTPS
SESSION_DAYS = int(os.environ.get("APS_SESSION_DAYS", "14"))

# Payments: "dev" = plan changes are recorded but nobody is charged.
# "live" stays disabled until a payment provider and commercial terms are approved.
PAYMENTS_MODE = os.environ.get("APS_PAYMENTS_MODE", "dev")

ALLOWED_EXT = {".jpg", ".jpeg", ".png", ".tif", ".tiff", ".webp"}

# ---------------------------------------------------------------- launch program
LAUNCH_SEATS = int(os.environ.get("APS_LAUNCH_SEATS", "10"))          # free founding seats (hard limit in DB)
TRIAL_DAYS = int(os.environ.get("APS_TRIAL_DAYS", "90"))              # free access period after verification
VERIFY_HOURS = int(os.environ.get("APS_VERIFY_HOURS", "24"))          # unverified seat is released after this
SIGNUPS_PER_IP_DAY = int(os.environ.get("APS_SIGNUPS_PER_IP_DAY", "2"))
PAID_PLANS_ENABLED = os.environ.get("APS_PAID_PLANS", "0") == "1"     # paid tiers exist in code but are OFF
BASE_URL = os.environ.get("APS_BASE_URL") or (f"https://{os.environ['SPACE_HOST']}" if os.environ.get("SPACE_HOST") else None)                             # public URL used in e-mail links

# e-mail (SMTP). Without it, messages wait in the admin "outbox" to be sent by hand.
SMTP_HOST = os.environ.get("APS_SMTP_HOST")
SMTP_PORT = int(os.environ.get("APS_SMTP_PORT", "587"))
SMTP_USER = os.environ.get("APS_SMTP_USER")
SMTP_PASSWORD = os.environ.get("APS_SMTP_PASSWORD")
SMTP_FROM = os.environ.get("APS_SMTP_FROM", "AI PHOTO STUDIO <no-reply@localhost>")
SMTP_SECURITY = os.environ.get("APS_SMTP_SECURITY", "starttls")     # starttls (587) | ssl (465) | none (local testing only)
# First-visit admin setup: open only while no admin exists, and only this many minutes after install.
SETUP_WINDOW_MIN = int(os.environ.get("APS_SETUP_WINDOW_MIN", "180"))
# Behind Nginx/Caddy/Cloudflare set 1 so the real client IP (X-Forwarded-For) is used for limits.
TRUST_PROXY = os.environ.get("APS_TRUST_PROXY", "0") == "1"
