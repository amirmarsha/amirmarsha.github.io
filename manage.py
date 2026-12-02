"""AI PHOTO STUDIO - admin command line.

    python manage.py create-admin you@example.com "Your Name"   create (or promote) the admin - asks for a password
    python manage.py check                                       production readiness check
    python manage.py send-test-email you@example.com             verify the e-mail provider settings
    python manage.py backup [folder]                             consistent backup of the database
    python manage.py gen-key                                     print a new 64-hex encryption key
    python manage.py launch-status                               seats taken / remaining
"""
import os
import sys
import getpass
import secrets
import sqlite3
import datetime

from werkzeug.security import generate_password_hash

from server import db, launch, config, mailer

COMMON = {"password", "password1", "12345678", "123456789", "1234567890", "qwerty123", "aiphotostudio", "admin123"}


def create_admin(email, name):
    db.init()
    email = launch.validate_email(email)
    norm = launch.normalize_email(email)
    pw = getpass.getpass("סיסמה למנהל (לפחות 12 תווים): ")
    if len(pw) < 12 or pw.lower() in COMMON or len(set(pw)) < 6:
        sys.exit("✗ הסיסמה חלשה מדי. נדרשים לפחות 12 תווים מגוונים.")
    if getpass.getpass("הקלד שוב: ") != pw:
        sys.exit("✗ הסיסמאות לא תואמות.")
    t = db.now()
    u = db.q1("SELECT id FROM users WHERE email_norm=?", (norm,))
    if u:
        db.ex("UPDATE users SET is_admin=1, status='active', verified_at=COALESCE(verified_at,?), pw_hash=? WHERE id=?",
              (t, generate_password_hash(pw), u["id"]))
        db.ex("UPDATE seats SET user_id=NULL, reserved_until=NULL, claimed_at=NULL WHERE user_id=?", (u["id"],))
        db.ex("DELETE FROM sessions WHERE user_id=?", (u["id"],))
        print("✓ המשתמש הקיים הוגדר כמנהל (ואם תפס מקום השקה, המקום שוחרר).")
        return
    db.ex("""INSERT INTO users(email,email_norm,name,pw_hash,plan,lang,status,is_admin,verified_at,period_start,created_at)
             VALUES(?,?,?,?,'studio','he','active',1,?,?,?)""", (email, norm, name, generate_password_hash(pw), t, t, t))
    print("✓ חשבון המנהל נוצר. הוא לא תופס אף אחד מעשרת המקומות.")


def ensure_admin_from_env():
    """For hosts without a shell (e.g. Hugging Face Spaces): create/refresh the admin from secrets
    APS_ADMIN_EMAIL + APS_ADMIN_PASSWORD at start-up. Never prints the password."""
    email, pw = os.environ.get("APS_ADMIN_EMAIL"), os.environ.get("APS_ADMIN_PASSWORD")
    db.init()
    if not email or not pw:
        print("ensure-admin: APS_ADMIN_EMAIL / APS_ADMIN_PASSWORD not set - skipped")
        return
    if len(pw) < 12:
        sys.exit("ensure-admin: APS_ADMIN_PASSWORD must be at least 12 characters")
    norm = launch.normalize_email(email)
    t = db.now()
    u = db.q1("SELECT id FROM users WHERE email_norm=?", (norm,))
    if u:
        db.ex("UPDATE users SET is_admin=1, status='active', verified_at=COALESCE(verified_at,?), pw_hash=? WHERE id=?",
              (t, generate_password_hash(pw), u["id"]))
        db.ex("UPDATE seats SET user_id=NULL, reserved_until=NULL, claimed_at=NULL WHERE user_id=?", (u["id"],))
    else:
        db.ex("""INSERT INTO users(email,email_norm,name,pw_hash,plan,lang,status,is_admin,verified_at,period_start,created_at)
                 VALUES(?,?,?,?,'studio','he','active',1,?,?,?)""",
              (email, norm, os.environ.get("APS_ADMIN_NAME", "Admin"), generate_password_hash(pw), t, t, t))
    print("ensure-admin: admin ready")


def check():
    db.init()
    ok_all = True

    def line(ok, text, fix=""):
        nonlocal ok_all
        ok_all &= ok
        print(("✓ " if ok else "✗ ") + text + ("" if ok or not fix else f"\n    ← {fix}"))

    line(bool(config.MASTER_KEY_HEX) and len(config.MASTER_KEY_HEX) == 64, "מפתח הצפנה קבוע (APS_MASTER_KEY)",
         "הריצו python manage.py gen-key, שמרו בקובץ .env ובמקום בטוח נוסף")
    line(bool(config.BASE_URL) and config.BASE_URL.startswith("https://"), f"כתובת ציבורית ב־HTTPS (APS_BASE_URL={config.BASE_URL})",
         "לדוגמה: APS_BASE_URL=https://aiphotostudio.co.il")
    line(config.SECURE_COOKIES, "עוגיות מאובטחות (APS_SECURE_COOKIES=1)")
    line(config.TRUST_PROXY, "זיהוי IP אמיתי מאחורי Caddy (APS_TRUST_PROXY=1)")
    line(not config.PAID_PLANS_ENABLED, "מסלולים בתשלום כבויים (אין חיובים)")
    line(mailer.smtp_configured(), "ספק מייל מוגדר (APS_SMTP_HOST)", "ראו מדריך ההעלאה, שלב ספק המייל (Brevo, חינם)")
    admins = db.q1("SELECT COUNT(*) c FROM users WHERE is_admin=1")["c"]
    line(admins > 0, f"חשבון מנהל קיים ({admins})", "python manage.py create-admin your@email.com \"השם שלך\"")
    st = launch.status()
    line(st["total"] == config.LAUNCH_SEATS, f"מקומות השקה: {st['taken']} תפוסים מתוך {st['total']}")
    try:
        p = os.path.join(config.DATA_DIR, ".write_test")
        open(p, "w").write("x")
        os.remove(p)
        line(True, f"תיקיית הנתונים ניתנת לכתיבה ({config.DATA_DIR})")
    except OSError as e:
        line(False, f"תיקיית הנתונים לא ניתנת לכתיבה: {e}")
    print("\n" + ("✓ המערכת מוכנה לעלייה לאוויר." if ok_all else "✗ יש פריטים לתקן לפני עלייה לאוויר."))
    return ok_all


def send_test_email(to):
    if not mailer.smtp_configured():
        sys.exit("✗ ספק מייל לא מוגדר. הגדירו APS_SMTP_HOST ושאר פרטי ה־SMTP בקובץ .env")
    try:
        mailer.send_now(to, "בדיקת מייל · AI PHOTO STUDIO", "אם קיבלתם את ההודעה הזו, שליחת המיילים עובדת. 👍🏾")
        print(f"✓ נשלח מייל בדיקה אל {to}. בדקו את תיבת הדואר (וגם את הספאם).")
    except Exception as e:  # noqa: BLE001
        sys.exit(f"✗ השליחה נכשלה: {type(e).__name__}: {e}")


def backup(folder=None):
    db.init()
    folder = folder or os.path.join(config.DATA_DIR, "backups")
    os.makedirs(folder, exist_ok=True)
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    dest = os.path.join(folder, f"studio-{stamp}.db")
    src = sqlite3.connect(config.DB_PATH)
    out = sqlite3.connect(dest)
    src.backup(out)          # consistent online backup, safe while the site is running
    out.close(), src.close()
    keep = sorted(f for f in os.listdir(folder) if f.startswith("studio-") and f.endswith(".db"))
    for old in keep[:-14]:   # keep the last 14 backups
        os.remove(os.path.join(folder, old))
    print(f"✓ גיבוי נשמר: {dest}")


if __name__ == "__main__":
    a = sys.argv[1:]
    if len(a) >= 2 and a[0] == "create-admin":
        create_admin(a[1], a[2] if len(a) > 2 else "Admin")
    elif a[:1] == ["ensure-admin"]:
        ensure_admin_from_env()
    elif a[:1] == ["check"]:
        sys.exit(0 if check() else 1)
    elif len(a) >= 2 and a[0] == "send-test-email":
        send_test_email(a[1])
    elif a[:1] == ["backup"]:
        backup(a[1] if len(a) > 1 else None)
    elif a[:1] == ["gen-key"]:
        print(secrets.token_hex(32))
    elif a[:1] == ["launch-status"]:
        db.init()
        print(launch.status())
    else:
        print(__doc__)
