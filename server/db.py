"""SQLite database (WAL mode). Swap for PostgreSQL in production by porting this module."""
import os
import json
import sqlite3
import time
import threading
from contextlib import contextmanager

from . import config

_local = threading.local()

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
  id INTEGER PRIMARY KEY, email TEXT UNIQUE NOT NULL, name TEXT NOT NULL, pw_hash TEXT NOT NULL,
  plan TEXT NOT NULL DEFAULT 'free', lang TEXT NOT NULL DEFAULT 'he',
  training_consent INTEGER NOT NULL DEFAULT 0, period_start REAL NOT NULL, images_used INTEGER NOT NULL DEFAULT 0,
  created_at REAL NOT NULL, status TEXT NOT NULL DEFAULT 'active', email_norm TEXT, is_admin INTEGER NOT NULL DEFAULT 0,
  verified_at REAL, trial_ends_at REAL, last_active_at REAL, images_total INTEGER NOT NULL DEFAULT 0,
  cancelled_at REAL, signup_ip TEXT);
CREATE TABLE IF NOT EXISTS sessions (
  token_hash TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  csrf TEXT NOT NULL, expires REAL NOT NULL);
CREATE TABLE IF NOT EXISTS style_profiles (
  id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  name TEXT NOT NULL, base_preset TEXT NOT NULL, params TEXT NOT NULL DEFAULT '{}', reference TEXT,
  created_at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS projects (
  id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  name TEXT NOT NULL, style TEXT NOT NULL DEFAULT 'portrait', profile_id INTEGER,
  created_at REAL NOT NULL, updated_at REAL NOT NULL, expires_at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS images (
  id INTEGER PRIMARY KEY, project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
  user_id INTEGER NOT NULL, filename TEXT NOT NULL, format TEXT, size INTEGER NOT NULL DEFAULT 0,
  width INTEGER, height INTEGER, status TEXT NOT NULL DEFAULT 'uploaded',
  analysis TEXT, quality TEXT, hash TEXT, duplicate_of INTEGER, overrides TEXT, report TEXT, error TEXT,
  out_size INTEGER NOT NULL DEFAULT 0, counted INTEGER NOT NULL DEFAULT 0, excluded INTEGER NOT NULL DEFAULT 0,
  created_at REAL NOT NULL, updated_at REAL NOT NULL);
CREATE INDEX IF NOT EXISTS idx_images_project ON images(project_id);
CREATE TABLE IF NOT EXISTS jobs (
  id INTEGER PRIMARY KEY, image_id INTEGER NOT NULL, user_id INTEGER NOT NULL, kind TEXT NOT NULL,
  priority INTEGER NOT NULL DEFAULT 5, status TEXT NOT NULL DEFAULT 'queued', attempts INTEGER NOT NULL DEFAULT 0,
  worker TEXT, created_at REAL NOT NULL, started_at REAL, finished_at REAL);
CREATE INDEX IF NOT EXISTS idx_jobs_status ON jobs(status, priority, id);
-- Launch seats: one row per seat. A seat is taken when user_id is set; UNIQUE(user_id) + the
-- conditional UPDATE inside a BEGIN IMMEDIATE transaction make double-booking impossible.
CREATE TABLE IF NOT EXISTS seats (
  seat_no INTEGER PRIMARY KEY, kind TEXT NOT NULL DEFAULT 'public',
  user_id INTEGER UNIQUE REFERENCES users(id) ON DELETE SET NULL,
  reserved_email TEXT, invite_hash TEXT UNIQUE, reserved_until REAL, claimed_at REAL, created_at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS email_tokens (
  token_hash TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  purpose TEXT NOT NULL, expires REAL NOT NULL, used INTEGER NOT NULL DEFAULT 0, created_at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS waitlist (
  id INTEGER PRIMARY KEY, email TEXT NOT NULL, email_norm TEXT NOT NULL UNIQUE, name TEXT, created_at REAL NOT NULL,
  invited_at REAL);
CREATE TABLE IF NOT EXISTS outbox (
  id INTEGER PRIMARY KEY, to_email TEXT NOT NULL, subject TEXT NOT NULL, body TEXT NOT NULL, link TEXT,
  status TEXT NOT NULL, error TEXT, created_at REAL NOT NULL, sent_at REAL);
CREATE TABLE IF NOT EXISTS signups (ip TEXT NOT NULL, created_at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS feedback (
  id INTEGER PRIMARY KEY, user_id INTEGER REFERENCES users(id) ON DELETE SET NULL, rating INTEGER,
  message TEXT NOT NULL, page TEXT, created_at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS audit_log (
  id INTEGER PRIMARY KEY, admin_id INTEGER, action TEXT NOT NULL, target_user_id INTEGER, detail TEXT,
  created_at REAL NOT NULL);
-- "This edit didn't work" reports. share_image=1 only when the photographer explicitly
-- allowed the team to look at that one photo; otherwise only numbers are visible.
CREATE TABLE IF NOT EXISTS edit_reports (
  id INTEGER PRIMARY KEY, image_id INTEGER, user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  project_id INTEGER, filename TEXT, reasons TEXT NOT NULL, comment TEXT, share_image INTEGER NOT NULL DEFAULT 0,
  style TEXT, overrides TEXT, analysis TEXT, report TEXT, status TEXT NOT NULL DEFAULT 'open', created_at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS billing_events (
  id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  from_plan TEXT, to_plan TEXT, mode TEXT NOT NULL, note TEXT, created_at REAL NOT NULL);
"""


def connect() -> sqlite3.Connection:
    conn = getattr(_local, "conn", None)
    if conn is None:
        os.makedirs(os.path.dirname(config.DB_PATH), exist_ok=True)
        conn = sqlite3.connect(config.DB_PATH, timeout=30, isolation_level=None, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("PRAGMA busy_timeout=30000")
        _local.conn = conn
    return conn


USER_COLUMNS = {
    "status": "TEXT NOT NULL DEFAULT 'active'", "email_norm": "TEXT", "is_admin": "INTEGER NOT NULL DEFAULT 0",
    "verified_at": "REAL", "trial_ends_at": "REAL", "last_active_at": "REAL",
    "images_total": "INTEGER NOT NULL DEFAULT 0", "cancelled_at": "REAL", "signup_ip": "TEXT"}


def init():
    from . import config
    conn = connect()
    conn.executescript(SCHEMA)
    # migrate databases created by v1 (adds columns, never drops data)
    have = {r["name"] for r in conn.execute("PRAGMA table_info(users)")}
    for col, decl in USER_COLUMNS.items():
        if col not in have:
            conn.execute(f"ALTER TABLE users ADD COLUMN {col} {decl}")
    from .launch import normalize_email
    for r in conn.execute("SELECT id, email FROM users WHERE email_norm IS NULL").fetchall():
        conn.execute("UPDATE users SET email_norm=? WHERE id=?", (normalize_email(r["email"]), r["id"]))
    conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_users_email_norm ON users(email_norm)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_signups_ip ON signups(ip, created_at)")
    conn.execute("INSERT OR IGNORE INTO settings(key,value) VALUES('installed_at', ?)", (str(time.time()),))
    # seed the public launch seats (idempotent; never removes seats)
    n = conn.execute("SELECT COUNT(*) c FROM seats WHERE kind='public'").fetchone()["c"]
    for i in range(n, config.LAUNCH_SEATS):
        conn.execute("INSERT INTO seats(kind, created_at) VALUES('public', ?)", (time.time(),))


@contextmanager
def tx():
    """Write transaction that takes the database write lock up-front (BEGIN IMMEDIATE).
    Concurrent writers - other threads or other processes - wait their turn, so
    check-then-claim logic inside is race-free."""
    conn = connect()
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
        conn.execute("COMMIT")
    except BaseException:
        conn.execute("ROLLBACK")
        raise


def reset_for_tests():
    conn = connect()
    for t in ("jobs", "images", "projects", "style_profiles", "sessions", "email_tokens", "seats", "waitlist",
              "outbox", "signups", "feedback", "audit_log", "billing_events", "edit_reports", "settings", "users"):
        conn.execute(f"DELETE FROM {t}")
    init()


def q(sql, args=()):
    return connect().execute(sql, args).fetchall()


def q1(sql, args=()):
    return connect().execute(sql, args).fetchone()


def ex(sql, args=()):
    return connect().execute(sql, args)


def now():
    return time.time()


def j(v):
    return json.dumps(v, ensure_ascii=False) if v is not None else None


def uj(v, default=None):
    return json.loads(v) if v else default
