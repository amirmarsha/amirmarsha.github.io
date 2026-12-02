"""Founding launch program: 10 free seats, e-mail verification, waitlist and invitations.

Seat guarantee
--------------
Seats are rows in the `seats` table. Registration runs inside `db.tx()` (BEGIN IMMEDIATE),
which takes the database write lock before reading, so two registrations - from two
threads, two processes or two servers sharing the DB file - are strictly serialised.
On top of that the claim itself is a conditional UPDATE (`... WHERE user_id IS NULL`) and
`seats.user_id` is UNIQUE, so even a bug elsewhere could not put two users on one seat.

An unverified registration holds its seat for VERIFY_HOURS only; after that the account
is removed and the seat returns to the pool, so fake sign-ups cannot block real photographers.
"""
import hashlib
import re
import secrets

from . import config, db, mailer

DISPOSABLE = {
    "mailinator.com", "guerrillamail.com", "guerrillamail.net", "sharklasers.com", "10minutemail.com",
    "10minutemail.net", "tempmail.com", "temp-mail.org", "temp-mail.io", "tempmail.net", "yopmail.com",
    "yopmail.net", "throwawaymail.com", "trashmail.com", "getnada.com", "nada.email", "dispostable.com",
    "maildrop.cc", "mintemail.com", "fakeinbox.com", "mailnesia.com", "moakt.com", "emailondeck.com",
    "spamgourmet.com", "mohmal.com", "burnermail.io", "tempr.email", "discard.email", "inboxkitten.com",
    "mailpoof.com", "mytemp.email", "tmpmail.org", "tmail.ws", "emltmp.com", "luxusmail.org",
}
EMAIL_RE = re.compile(r"^[^@\s]{1,64}@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")


class LaunchError(Exception):
    def __init__(self, code, message, status=400):
        super().__init__(message)
        self.code, self.message, self.status = code, message, status


def normalize_email(email: str) -> str:
    """Canonical form used for duplicate detection: case-insensitive, ignores +tags,
    and for Gmail also ignores dots (j.o.e+x@gmail.com == joe@gmail.com)."""
    email = (email or "").strip().lower()
    if "@" not in email:
        return email
    local, domain = email.rsplit("@", 1)
    local = local.split("+", 1)[0]
    if domain in ("gmail.com", "googlemail.com"):
        local = local.replace(".", "")
        domain = "gmail.com"
    return f"{local}@{domain}"


def validate_email(email: str):
    email = (email or "").strip()
    if not EMAIL_RE.match(email) or len(email) > 200:
        raise LaunchError("bad_email", "Invalid email")
    domain = email.rsplit("@", 1)[1].lower()
    if domain in DISPOSABLE or any(domain.endswith("." + d) for d in DISPOSABLE):
        raise LaunchError("disposable_email", "Temporary e-mail addresses are not accepted")
    return email


def _h(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


# ------------------------------------------------------------------ seats
def release_expired(conn=None):
    """Remove unverified registrations whose hold expired - frees their seats (ON DELETE SET NULL)."""
    t = db.now()
    ids = [r["id"] for r in db.q("""SELECT u.id FROM users u JOIN seats s ON s.user_id=u.id
                                    WHERE u.status='pending' AND s.reserved_until IS NOT NULL AND s.reserved_until < ?""", (t,))]
    for uid in ids:
        db.ex("DELETE FROM users WHERE id=?", (uid,))
    # pending users that somehow have no seat at all are cleaned too
    db.ex("DELETE FROM users WHERE status='pending' AND created_at < ? AND id NOT IN (SELECT user_id FROM seats WHERE user_id IS NOT NULL)",
          (t - config.VERIFY_HOURS * 3600,))
    return len(ids)


def status() -> dict:
    """Public counter. Pending (unverified) registrations count as taken while their hold lasts."""
    release_expired()
    r = db.q1("SELECT COUNT(*) total, SUM(user_id IS NOT NULL) taken FROM seats WHERE kind='public'")
    total, taken = int(r["total"] or 0), int(r["taken"] or 0)
    return {"total": total, "taken": taken, "remaining": max(0, total - taken), "open": taken < total,
            "trial_days": config.TRIAL_DAYS, "paid_plans_enabled": config.PAID_PLANS_ENABLED}


def _ip_limited(ip: str) -> bool:
    if not ip or config.SIGNUPS_PER_IP_DAY <= 0:
        return False
    n = db.q1("SELECT COUNT(*) c FROM signups WHERE ip=? AND created_at > ?", (ip, db.now() - 86400))["c"]
    return n >= config.SIGNUPS_PER_IP_DAY


def register(email: str, name: str, pw_hash: str, lang: str, ip: str, invite: str | None = None) -> int:
    """Atomically create a pending account and claim a seat. Returns user id."""
    email = validate_email(email)
    norm = normalize_email(email)
    with db.tx() as conn:
        release_expired()
        if conn.execute("SELECT 1 FROM users WHERE email_norm=?", (norm,)).fetchone():
            raise LaunchError("email_taken", "This e-mail is already registered", 409)
        if _ip_limited(ip):
            raise LaunchError("ip_limited", "Too many sign-ups from this network today", 429)
        if invite:
            seat = conn.execute("SELECT * FROM seats WHERE invite_hash=? AND user_id IS NULL", (_h(invite),)).fetchone()
            if not seat:
                raise LaunchError("bad_invite", "This invitation is invalid or was already used", 400)
            if seat["reserved_email"] and normalize_email(seat["reserved_email"]) != norm:
                raise LaunchError("invite_email", "This invitation belongs to a different e-mail address", 403)
        else:
            seat = conn.execute("""SELECT * FROM seats WHERE kind='public' AND user_id IS NULL
                                   ORDER BY seat_no LIMIT 1""").fetchone()
            if not seat:
                raise LaunchError("launch_full", "All founding seats are taken", 409)
        t = db.now()
        uid = conn.execute("""INSERT INTO users(email,email_norm,name,pw_hash,plan,lang,status,period_start,created_at,signup_ip)
                              VALUES(?,?,?,?, 'launch', ?, 'pending', ?, ?, ?)""",
                           (email, norm, name, pw_hash, lang, t, t, ip)).lastrowid
        cur = conn.execute("""UPDATE seats SET user_id=?, claimed_at=?, reserved_until=? WHERE seat_no=? AND user_id IS NULL""",
                           (uid, t, t + config.VERIFY_HOURS * 3600, seat["seat_no"]))
        if cur.rowcount != 1:        # defence in depth - cannot happen under the write lock
            raise LaunchError("launch_full", "Seat was taken, please retry", 409)
        conn.execute("INSERT INTO signups(ip, created_at) VALUES(?, ?)", (ip or "", t))
    return uid


def send_verification(user, base_url: str):
    token = secrets.token_urlsafe(32)
    db.ex("UPDATE email_tokens SET used=1 WHERE user_id=? AND purpose='verify'", (user["id"],))
    db.ex("INSERT INTO email_tokens(token_hash,user_id,purpose,expires,created_at) VALUES(?,?,?,?,?)",
          (_h(token), user["id"], "verify", db.now() + config.VERIFY_HOURS * 3600, db.now()))
    link = f"{base_url.rstrip('/')}/#/verify?token={token}"
    he = user["lang"] == "he"
    subject = "אימות כתובת המייל · AI PHOTO STUDIO" if he else "Verify your e-mail · AI PHOTO STUDIO"
    body = (f"שלום {user['name']},\n\nשמרנו לך מקום בתוכנית המייסדים של AI PHOTO STUDIO.\n"
            f"כדי להפעיל את החשבון, לחצו על הקישור תוך {config.VERIFY_HOURS} שעות:\n\n{link}\n\n"
            "אם לא נרשמת, אפשר להתעלם מההודעה.\n\nצוות AI PHOTO STUDIO") if he else (
            f"Hi {user['name']},\n\nYour founding seat at AI PHOTO STUDIO is reserved.\n"
            f"Activate your account within {config.VERIFY_HOURS} hours:\n\n{link}\n\n"
            "If you didn't sign up, just ignore this e-mail.\n\nThe AI PHOTO STUDIO team")
    mailer.send(user["email"], subject, body, link)
    return link


def verify(token: str) -> int:
    with db.tx() as conn:
        row = conn.execute("""SELECT * FROM email_tokens WHERE token_hash=? AND purpose='verify' AND used=0 AND expires>?""",
                           (_h(token or ""), db.now())).fetchone()
        if not row:
            raise LaunchError("bad_token", "The link is invalid or expired", 400)
        activate(row["user_id"], conn)
        conn.execute("UPDATE email_tokens SET used=1 WHERE user_id=? AND purpose='verify'", (row["user_id"],))
    return row["user_id"]


def activate(user_id: int, conn=None):
    """Mark verified + start the free period (keeps an existing later end date)."""
    c = conn or db.connect()
    t = db.now()
    u = c.execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone()
    ends = max(u["trial_ends_at"] or 0, t + config.TRIAL_DAYS * 86400)
    c.execute("UPDATE users SET status='active', verified_at=COALESCE(verified_at, ?), trial_ends_at=? WHERE id=?",
              (t, ends, user_id))
    c.execute("UPDATE seats SET reserved_until=NULL WHERE user_id=?", (user_id,))


def user_state(u) -> str:
    """pending | active | expired | cancelled"""
    if u["is_admin"]:
        return "active"
    if u["status"] in ("pending", "cancelled"):
        return u["status"]
    if u["trial_ends_at"] and u["trial_ends_at"] < db.now() and u["plan"] == "launch":
        return "expired"
    return "active"


# ------------------------------------------------------------------ waitlist & invitations
def join_waitlist(email: str, name: str):
    email = validate_email(email)
    norm = normalize_email(email)
    if db.q1("SELECT 1 FROM users WHERE email_norm=?", (norm,)):
        raise LaunchError("email_taken", "This e-mail is already registered", 409)
    db.ex("INSERT OR IGNORE INTO waitlist(email,email_norm,name,created_at) VALUES(?,?,?,?)",
          (email, norm, (name or "")[:80], db.now()))


def create_invite(email: str, base_url: str, lang: str = "he") -> str:
    """Admin grant: an extra, dedicated seat for one e-mail. Does not touch the public 10."""
    email = validate_email(email)
    norm = normalize_email(email)
    if db.q1("SELECT 1 FROM users WHERE email_norm=?", (norm,)):
        raise LaunchError("email_taken", "This e-mail already has an account", 409)
    token = secrets.token_urlsafe(24)
    with db.tx() as conn:
        old = conn.execute("SELECT seat_no FROM seats WHERE kind='granted' AND user_id IS NULL AND reserved_email=?",
                           (email,)).fetchone()
        if old:
            conn.execute("UPDATE seats SET invite_hash=? WHERE seat_no=?", (_h(token), old["seat_no"]))
        else:
            conn.execute("INSERT INTO seats(kind,reserved_email,invite_hash,created_at) VALUES('granted',?,?,?)",
                         (email, _h(token), db.now()))
        conn.execute("UPDATE waitlist SET invited_at=? WHERE email_norm=?", (db.now(), norm))
    link = f"{base_url.rstrip('/')}/#/register?invite={token}&email={email}"
    he = lang == "he"
    mailer.send(email, "הוזמנת ל־AI PHOTO STUDIO" if he else "You're invited to AI PHOTO STUDIO",
                (f"שלום,\n\nפתחנו עבורך מקום אישי בתוכנית המייסדים של AI PHOTO STUDIO: גישה מלאה, בחינם, בלי כרטיס אשראי.\n\n"
                 f"להרשמה:\n{link}\n\nצוות AI PHOTO STUDIO") if he else
                (f"Hi,\n\nWe opened a personal founding seat for you at AI PHOTO STUDIO: full access, free, no card.\n\n"
                 f"Sign up here:\n{link}\n\nThe AI PHOTO STUDIO team"), link)
    return link


# ------------------------------------------------------------------ password reset
RESET_MINUTES = 60


def request_password_reset(email: str, base_url: str):
    """Always behaves the same whether or not the account exists (no account enumeration)."""
    norm = normalize_email(email or "")
    u = db.q1("SELECT * FROM users WHERE email_norm=? AND status!='cancelled'", (norm,))
    if not u:
        return None
    token = secrets.token_urlsafe(32)
    db.ex("UPDATE email_tokens SET used=1 WHERE user_id=? AND purpose='reset'", (u["id"],))
    db.ex("INSERT INTO email_tokens(token_hash,user_id,purpose,expires,created_at) VALUES(?,?,?,?,?)",
          (_h(token), u["id"], "reset", db.now() + RESET_MINUTES * 60, db.now()))
    link = f"{base_url.rstrip('/')}/#/reset?token={token}"
    he = u["lang"] == "he"
    mailer.send(u["email"], "איפוס סיסמה · AI PHOTO STUDIO" if he else "Reset your password · AI PHOTO STUDIO",
                (f"שלום {u['name']},\n\nביקשת לאפס את הסיסמה. הקישור תקף לשעה אחת ולשימוש אחד:\n\n{link}\n\n"
                 "אם לא ביקשת, אפשר להתעלם. הסיסמה הנוכחית נשארת בתוקף.\n\nצוות AI PHOTO STUDIO") if he else
                (f"Hi {u['name']},\n\nYou asked to reset your password. This link works once, for one hour:\n\n{link}\n\n"
                 "If it wasn't you, ignore this e-mail - your password stays the same.\n\nThe AI PHOTO STUDIO team"), link)
    return link


def reset_password(token: str, pw_hash: str) -> int:
    with db.tx() as conn:
        row = conn.execute("SELECT * FROM email_tokens WHERE token_hash=? AND purpose='reset' AND used=0 AND expires>?",
                           (_h(token or ""), db.now())).fetchone()
        if not row:
            raise LaunchError("bad_token", "The link is invalid or expired", 400)
        conn.execute("UPDATE users SET pw_hash=? WHERE id=?", (pw_hash, row["user_id"]))
        conn.execute("UPDATE email_tokens SET used=1 WHERE user_id=? AND purpose='reset'", (row["user_id"],))
        conn.execute("DELETE FROM sessions WHERE user_id=?", (row["user_id"],))   # log out everywhere
        # the link arrived by e-mail, so it also proves the address
        u = conn.execute("SELECT status FROM users WHERE id=?", (row["user_id"],)).fetchone()
        if u["status"] == "pending":
            activate(row["user_id"], conn)
    return row["user_id"]
