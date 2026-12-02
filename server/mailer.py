"""Outgoing e-mail.

Every message is first written to the `outbox` table. When SMTP is configured it is sent
right away; otherwise it stays in the outbox with status 'manual' and the admin dashboard
shows it (including the verification link) so it can be forwarded by hand. Nothing is lost.
"""
import smtplib
import ssl
import threading
from email.message import EmailMessage

from . import config, db


def smtp_configured() -> bool:
    return bool(config.SMTP_HOST)


def _build(to, subject, body):
    msg = EmailMessage()
    msg["From"] = config.SMTP_FROM
    msg["To"] = to
    msg["Subject"] = subject
    msg.set_content(body)
    return msg


def send_now(to, subject, body):
    """Synchronous SMTP delivery. Raises on failure."""
    msg = _build(to, subject, body)
    ctx = ssl.create_default_context()
    sec = config.SMTP_SECURITY if config.SMTP_PORT != 465 else "ssl"
    cls = smtplib.SMTP_SSL if sec == "ssl" else smtplib.SMTP
    kw = {"context": ctx} if sec == "ssl" else {}
    with cls(config.SMTP_HOST, config.SMTP_PORT, timeout=20, **kw) as s:
        if sec == "starttls":
            s.starttls(context=ctx)
        if config.SMTP_USER:
            s.login(config.SMTP_USER, config.SMTP_PASSWORD or "")
        s.send_message(msg)


def _deliver(outbox_id, to, subject, body):
    try:
        send_now(to, subject, body)
        db.ex("UPDATE outbox SET status='sent', sent_at=? WHERE id=?", (db.now(), outbox_id))
    except Exception as e:  # noqa: BLE001
        db.ex("UPDATE outbox SET status='failed', error=? WHERE id=?", (f"{type(e).__name__}: {e}"[:300], outbox_id))


def retry_failed():
    """Called by the worker: re-send messages that failed (e.g. provider hiccup), up to 24h old."""
    if not smtp_configured():
        return
    for m in db.q("SELECT * FROM outbox WHERE status IN ('failed','queued') AND created_at > ? AND created_at < ?",
                  (db.now() - 86400, db.now() - 60)):
        _deliver(m["id"], m["to_email"], m["subject"], m["body"])


def send(to: str, subject: str, body: str, link: str | None = None) -> int:
    status = "queued" if smtp_configured() else "manual"
    oid = db.ex("INSERT INTO outbox(to_email,subject,body,link,status,created_at) VALUES(?,?,?,?,?,?)",
                (to, subject, body, link, status, db.now())).lastrowid
    if smtp_configured():
        threading.Thread(target=_deliver, args=(oid, to, subject, body), daemon=True).start()
    else:
        print(f"[mail:manual] to={to} subject={subject!r} link={link}")
    return oid
