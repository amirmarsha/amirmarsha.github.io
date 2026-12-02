"""AI Photo Studio - HTTP API + web app."""
import os
import io
import re
import sys
import time
import zipfile
import hashlib
import secrets
import threading
from functools import wraps
from collections import defaultdict

from flask import Flask, request, jsonify, g, send_from_directory, Response, abort
from werkzeug.security import generate_password_hash, check_password_hash

from . import config, db, storage, worker, launch
from .launch import LaunchError, user_state
from .plans import PLANS, public_plans

sys.path.insert(0, config.BASE_DIR)
import engine  # noqa: E402

STATIC = os.path.join(config.BASE_DIR, "web")
app = Flask(__name__, static_folder=None)
if config.TRUST_PROXY:
    from werkzeug.middleware.proxy_fix import ProxyFix
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)
app.config["MAX_CONTENT_LENGTH"] = config.MAX_UPLOAD_MB * 1024 * 1024


def err(code, msg, status=400, **extra):
    return jsonify({"error": code, "message": msg, **extra}), status


# ------------------------------------------------------------------ security
@app.after_request
def headers(resp):
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["X-Frame-Options"] = "DENY"
    resp.headers["Referrer-Policy"] = "same-origin"
    resp.headers["Content-Security-Policy"] = (
        "default-src 'self'; img-src 'self' blob: data:; style-src 'self' 'unsafe-inline'; "
        "script-src 'self'; connect-src 'self'; frame-ancestors 'none'")
    if config.SECURE_COOKIES:
        resp.headers["Strict-Transport-Security"] = "max-age=31536000"
    return resp


_attempts = defaultdict(list)
_attempts_lock = threading.Lock()


def rate_limited(key, limit=10, window=600):
    t = time.time()
    with _attempts_lock:
        _attempts[key] = [x for x in _attempts[key] if t - x < window]
        if len(_attempts[key]) >= limit:
            return True
        _attempts[key].append(t)
    return False


def _hash(tok):
    return hashlib.sha256(tok.encode()).hexdigest()


def current_user():
    tok = request.cookies.get("aps_session")
    if not tok:
        return None, None
    s = db.q1("SELECT * FROM sessions WHERE token_hash=? AND expires>?", (_hash(tok), db.now()))
    if not s:
        return None, None
    u = db.q1("SELECT * FROM users WHERE id=?", (s["user_id"],))
    return u, s


def auth(fn=None, need="verified"):
    """need: 'any' (logged in), 'verified' (e-mail verified; read access, also after the free
    period ends), 'active' (verified + free period running: uploads and processing), 'admin'."""
    def deco(f):
        @wraps(f)
        def wrapper(*a, **kw):
            u, s = current_user()
            if not u:
                return err("unauthorized", "Login required", 401)
            if request.method not in ("GET", "HEAD") and request.headers.get("X-CSRF-Token") != s["csrf"]:
                return err("csrf", "Invalid CSRF token", 403)
            state = user_state(u)
            if state == "cancelled":
                return err("cancelled", "This account was closed", 403)
            if need in ("verified", "active", "admin") and state == "pending":
                return err("not_verified", "Please verify your e-mail first", 403)
            if need == "active" and state == "expired":
                return err("trial_ended", "Your free period has ended - you can still view and download your photos", 403)
            if need == "admin" and not u["is_admin"]:
                return err("forbidden", "Admins only", 403)
            g.user, g.session, g.state = u, s, state
            if not u["last_active_at"] or db.now() - u["last_active_at"] > 300:
                db.ex("UPDATE users SET last_active_at=? WHERE id=?", (db.now(), u["id"]))
            _roll_period(u)
            return f(*a, **kw)
        return wrapper
    return deco(fn) if fn else deco


def base_url():
    return config.BASE_URL or request.host_url


def _quota(plan):
    return plan.get("beta_quota") or plan["images_per_month"]


def _roll_period(u):
    if PLANS.get(u["plan"], {}).get("beta_quota"):
        return                          # beta quota covers the whole beta period - never resets by itself
    if db.now() - u["period_start"] > 30 * 86400:
        db.ex("UPDATE users SET images_used=0, period_start=? WHERE id=?", (db.now(), u["id"]))
        g.user = db.q1("SELECT * FROM users WHERE id=?", (u["id"],))


def _start_session(user_id):
    tok = secrets.token_urlsafe(32)
    csrf = secrets.token_urlsafe(24)
    db.ex("INSERT INTO sessions(token_hash,user_id,csrf,expires) VALUES(?,?,?,?)",
          (_hash(tok), user_id, csrf, db.now() + config.SESSION_DAYS * 86400))
    resp = jsonify({"ok": True, "csrf": csrf, "user": _user_json(db.q1("SELECT * FROM users WHERE id=?", (user_id,)))})
    resp.set_cookie("aps_session", tok, max_age=config.SESSION_DAYS * 86400, httponly=True,
                    secure=config.SECURE_COOKIES, samesite="Lax", path="/")
    return resp


def _storage_used(uid):
    r = db.q1("SELECT COALESCE(SUM(size+out_size),0) AS s FROM images WHERE user_id=?", (uid,))
    return int(r["s"])


def _user_json(u):
    plan = PLANS.get(u["plan"], PLANS["launch"])
    return {"id": u["id"], "email": u["email"], "name": u["name"], "plan": u["plan"], "lang": u["lang"],
            "training_consent": bool(u["training_consent"]), "state": user_state(u), "is_admin": bool(u["is_admin"]),
            "trial_ends_at": u["trial_ends_at"], "verified": bool(u["verified_at"]),
            "usage": {"images_used": u["images_used"], "images_limit": _quota(plan), "beta": bool(plan.get("beta_quota")),
                      "images_pending": db.q1("SELECT COUNT(*) c FROM images WHERE user_id=? AND counted=0", (u["id"],))["c"],
                      "storage_used": _storage_used(u["id"]), "storage_limit": plan["storage_bytes"],
                      "period_resets_at": u["period_start"] + 30 * 86400},
            "limits": {k: plan[k] for k in ("retention_days", "max_project_images", "custom_styles", "reference_styles")}}


# ------------------------------------------------------------------ auth
@app.post("/api/auth/register")
def register():
    d = request.get_json(silent=True) or {}
    if d.get("website"):                      # honeypot field - only bots fill it
        return err("bad_request", "Rejected", 400)
    name = (d.get("name") or "").strip()[:80]
    pw = d.get("password") or ""
    if rate_limited("reg:" + (request.remote_addr or ""), 20, 3600):
        return err("rate_limited", "Too many attempts", 429)
    if len(pw) < 8:
        return err("weak_password", "Password must be at least 8 characters")
    if not name:
        return err("bad_name", "Name required")
    lang = d.get("lang") if d.get("lang") in ("he", "en") else "he"
    if not db.q1("SELECT 1 FROM users WHERE is_admin=1"):
        return err("setup_pending", "The site is still being set up", 503)
    try:
        uid = launch.register(d.get("email", ""), name, generate_password_hash(pw), lang,
                              request.remote_addr or "", d.get("invite") or None)
    except LaunchError as e:
        return err(e.code, e.message, e.status, launch=launch.status())
    launch.send_verification(db.q1("SELECT * FROM users WHERE id=?", (uid,)), base_url())
    return _start_session(uid)


@app.post("/api/auth/login")
def login():
    d = request.get_json(silent=True) or {}
    email = launch.normalize_email(d.get("email") or "")
    if rate_limited("login:" + (request.remote_addr or "")) or rate_limited("login:" + email):
        return err("rate_limited", "Too many attempts, try again later", 429)
    u = db.q1("SELECT * FROM users WHERE email_norm=?", (email,))
    if not u or not check_password_hash(u["pw_hash"], d.get("password") or ""):
        return err("bad_credentials", "Wrong email or password", 401)
    if u["status"] == "cancelled":
        return err("cancelled", "This account was closed", 403)
    return _start_session(u["id"])


@app.get("/api/auth/verify")
def verify_email():
    try:
        uid = launch.verify(request.args.get("token", ""))
    except LaunchError as e:
        return err(e.code, e.message, e.status)
    return jsonify({"ok": True, "user_id": uid})


@app.post("/api/auth/resend")
@auth(need="any")
def resend_verification():
    if g.state != "pending":
        return jsonify({"ok": True, "already": True})
    if rate_limited("resend:%d" % g.user["id"], 3, 3600):
        return err("rate_limited", "Too many e-mails, try again later", 429)
    launch.send_verification(g.user, base_url())
    return jsonify({"ok": True})


@app.post("/api/auth/forgot")
def forgot_password():
    d = request.get_json(silent=True) or {}
    email = (d.get("email") or "").strip()
    ip = request.remote_addr or ""
    if rate_limited("forgot:" + ip, 5, 3600) or rate_limited("forgot:" + launch.normalize_email(email), 3, 3600):
        return err("rate_limited", "Too many attempts, try again later", 429)
    launch.request_password_reset(email, base_url())
    return jsonify({"ok": True})          # identical answer whether or not the account exists


@app.post("/api/auth/reset")
def reset_password():
    d = request.get_json(silent=True) or {}
    pw = d.get("password") or ""
    if len(pw) < 8:
        return err("weak_password", "Password must be at least 8 characters")
    if rate_limited("reset:" + (request.remote_addr or ""), 10, 3600):
        return err("rate_limited", "Too many attempts", 429)
    try:
        launch.reset_password(d.get("token", ""), generate_password_hash(pw))
    except LaunchError as e:
        return err(e.code, e.message, e.status)
    return jsonify({"ok": True})


def _setup_state():
    if db.q1("SELECT 1 FROM users WHERE is_admin=1"):
        return {"needed": False, "open": False}
    row = db.q1("SELECT value FROM settings WHERE key='installed_at'")
    installed = float(row["value"]) if row else db.now()
    return {"needed": True, "open": db.now() - installed < config.SETUP_WINDOW_MIN * 60}


@app.get("/api/setup")
def setup_status():
    return jsonify(_setup_state())


@app.post("/api/setup")
def setup_admin():
    """One-time creation of the admin account on a fresh install (no shell needed).
    Closes for good as soon as an admin exists, or when the install window expires."""
    d = request.get_json(silent=True) or {}
    if rate_limited("setup:" + (request.remote_addr or ""), 10, 3600):
        return err("rate_limited", "Too many attempts", 429)
    name = (d.get("name") or "").strip()[:80]
    pw = d.get("password") or ""
    if len(pw) < 12 or len(set(pw)) < 6:
        return err("weak_password", "Admin password must be at least 12 varied characters")
    if not name:
        return err("bad_name", "Name required")
    try:
        email = launch.validate_email(d.get("email", ""))
    except LaunchError as e:
        return err(e.code, e.message, e.status)
    with db.tx() as conn:
        if conn.execute("SELECT 1 FROM users WHERE is_admin=1").fetchone():
            return err("setup_closed", "Setup already completed", 403)
        st = _setup_state()
        if not st["open"]:
            return err("setup_closed", "The setup window has closed - use: python manage.py create-admin", 403)
        norm = launch.normalize_email(email)
        if conn.execute("SELECT 1 FROM users WHERE email_norm=?", (norm,)).fetchone():
            return err("email_taken", "This e-mail is already registered", 409)
        t = db.now()
        uid = conn.execute("""INSERT INTO users(email,email_norm,name,pw_hash,plan,lang,status,is_admin,verified_at,period_start,created_at)
                              VALUES(?,?,?,?,'studio','he','active',1,?,?,?)""",
                           (email, norm, name, generate_password_hash(pw), t, t, t)).lastrowid
    return _start_session(uid)


@app.get("/api/launch")
def launch_status():
    return jsonify(launch.status())


@app.post("/api/waitlist")
def waitlist():
    d = request.get_json(silent=True) or {}
    if d.get("website"):
        return err("bad_request", "Rejected", 400)
    if rate_limited("wl:" + (request.remote_addr or ""), 10, 3600):
        return err("rate_limited", "Too many attempts", 429)
    try:
        launch.join_waitlist(d.get("email", ""), d.get("name", ""))
    except LaunchError as e:
        return err(e.code, e.message, e.status)
    return jsonify({"ok": True})


@app.post("/api/feedback")
@auth
def feedback():
    d = request.get_json(silent=True) or {}
    msg = (d.get("message") or "").strip()[:4000]
    rating = d.get("rating")
    rating = int(rating) if str(rating).isdigit() and 1 <= int(rating) <= 5 else None
    if not msg and not rating:
        return err("empty", "Write a few words or choose a rating")
    if rate_limited("fb:%d" % g.user["id"], 20, 3600):
        return err("rate_limited", "Too many messages", 429)
    db.ex("INSERT INTO feedback(user_id,rating,message,page,created_at) VALUES(?,?,?,?,?)",
          (g.user["id"], rating, msg, (d.get("page") or "")[:100], db.now()))
    return jsonify({"ok": True})


@app.post("/api/auth/logout")
@auth(need="any")
def logout():
    db.ex("DELETE FROM sessions WHERE token_hash=?", (g.session["token_hash"],))
    resp = jsonify({"ok": True})
    resp.delete_cookie("aps_session", path="/")
    return resp


@app.get("/api/me")
@auth(need="any")
def me():
    return jsonify({"user": _user_json(g.user), "csrf": g.session["csrf"], "payments_mode": config.PAYMENTS_MODE,
                    "paid_plans_enabled": config.PAID_PLANS_ENABLED})


@app.patch("/api/me")
@auth(need="any")
def update_me():
    d = request.get_json(silent=True) or {}
    if "name" in d and str(d["name"]).strip():
        db.ex("UPDATE users SET name=? WHERE id=?", (str(d["name"]).strip()[:80], g.user["id"]))
    if d.get("lang") in ("he", "en"):
        db.ex("UPDATE users SET lang=? WHERE id=?", (d["lang"], g.user["id"]))
    if "training_consent" in d:
        db.ex("UPDATE users SET training_consent=? WHERE id=?", (1 if d["training_consent"] is True else 0, g.user["id"]))
    if d.get("new_password"):
        if not check_password_hash(g.user["pw_hash"], d.get("current_password") or ""):
            return err("bad_credentials", "Current password is wrong", 403)
        if len(d["new_password"]) < 8:
            return err("weak_password", "Password must be at least 8 characters")
        db.ex("UPDATE users SET pw_hash=? WHERE id=?", (generate_password_hash(d["new_password"]), g.user["id"]))
        db.ex("DELETE FROM sessions WHERE user_id=? AND token_hash<>?", (g.user["id"], g.session["token_hash"]))
    return jsonify({"user": _user_json(db.q1("SELECT * FROM users WHERE id=?", (g.user["id"],)))})


@app.delete("/api/me")
@auth(need="any")
def delete_me():
    d = request.get_json(silent=True) or {}
    if not check_password_hash(g.user["pw_hash"], d.get("password") or ""):
        return err("bad_credentials", "Password is wrong", 403)
    uid = g.user["id"]
    if g.user["is_admin"] and db.q1("SELECT COUNT(*) c FROM users WHERE is_admin=1")["c"] <= 1:
        return err("last_admin", "The last admin account cannot be deleted", 400)
    storage.delete_prefix(f"u{uid}")
    db.ex("DELETE FROM jobs WHERE user_id=?", (uid,))
    db.ex("DELETE FROM images WHERE user_id=?", (uid,))
    db.ex("DELETE FROM users WHERE id=?", (uid,))
    resp = jsonify({"ok": True})
    resp.delete_cookie("aps_session", path="/")
    return resp


# ------------------------------------------------------------------ catalogue
@app.get("/api/styles")
def styles():
    return jsonify({"presets": engine.preset_list(), "adjustable": engine.ADJUSTABLE})


@app.get("/api/plans")
def plans():
    return jsonify({"plans": public_plans(config.PAID_PLANS_ENABLED), "payments_mode": config.PAYMENTS_MODE,
                    "paid_plans_enabled": config.PAID_PLANS_ENABLED})


# ------------------------------------------------------------------ billing (no real charging)
@app.post("/api/billing/change-plan")
@auth
def change_plan():
    d = request.get_json(silent=True) or {}
    plan = d.get("plan")
    if not config.PAID_PLANS_ENABLED:
        return err("paid_plans_disabled", "Paid plans are not active during the launch program", 403)
    if plan not in PLANS or plan == "launch":
        return err("bad_plan", "Unknown plan")
    if config.PAYMENTS_MODE != "dev":
        return err("payments_not_configured",
                   "Payments are not connected yet - a payment provider must be approved first", 501)
    db.ex("INSERT INTO billing_events(user_id,from_plan,to_plan,mode,note,created_at) VALUES(?,?,?,?,?,?)",
          (g.user["id"], g.user["plan"], plan, "dev", "development mode - no charge", db.now()))
    db.ex("UPDATE users SET plan=? WHERE id=?", (plan, g.user["id"]))
    days = PLANS[plan]["retention_days"]
    db.ex("UPDATE projects SET expires_at=updated_at+? WHERE user_id=?", (days * 86400, g.user["id"]))
    return jsonify({"user": _user_json(db.q1("SELECT * FROM users WHERE id=?", (g.user["id"],))), "charged": False})


@app.get("/api/billing/history")
@auth
def billing_history():
    rows = db.q("SELECT from_plan,to_plan,mode,note,created_at FROM billing_events WHERE user_id=? ORDER BY id DESC",
                (g.user["id"],))
    return jsonify({"events": [dict(r) for r in rows]})


# ------------------------------------------------------------------ style profiles
def _profile_json(p):
    return {"id": p["id"], "name": p["name"], "base_preset": p["base_preset"], "params": db.uj(p["params"], {}),
            "has_reference": bool(p["reference"]), "created_at": p["created_at"]}


@app.get("/api/profiles")
@auth
def list_profiles():
    rows = db.q("SELECT * FROM style_profiles WHERE user_id=? ORDER BY id DESC", (g.user["id"],))
    return jsonify({"profiles": [_profile_json(r) for r in rows]})


def _clean_profile_params(raw):
    out = {}
    for k, (lo, hi) in engine.ADJUSTABLE.items():
        if k in raw and raw[k] is not None:
            try:
                out[k] = max(lo, min(hi, float(raw[k])))
            except (TypeError, ValueError):
                pass
    if "reference_strength" in raw:
        out["reference_strength"] = max(0.0, min(1.0, float(raw["reference_strength"])))
    return out


@app.post("/api/profiles")
@auth(need="active")
def create_profile():
    plan = PLANS.get(g.user["plan"], PLANS["launch"])
    count = db.q1("SELECT COUNT(*) c FROM style_profiles WHERE user_id=?", (g.user["id"],))["c"]
    if count >= plan["custom_styles"]:
        return err("quota_styles", "Personal style limit reached for your plan", 402)
    if request.content_type and request.content_type.startswith("multipart"):
        import json
        d = json.loads(request.form.get("data", "{}"))
        ref_file = request.files.get("reference")
    else:
        d, ref_file = (request.get_json(silent=True) or {}), None
    name = (d.get("name") or "").strip()[:60]
    base = d.get("base_preset") if d.get("base_preset") in engine.PRESETS else "portrait"
    if not name:
        return err("bad_name", "Name required")
    reference = None
    if ref_file:
        if not plan["reference_styles"]:
            return err("plan_feature", "Learning from a reference photo requires a paid plan", 402)
        try:
            reference = engine.reference_from_bytes(ref_file.read())
        except Exception:  # noqa: BLE001
            return err("bad_image", "Reference image could not be read")
    params = _clean_profile_params(d.get("params") or {})
    if reference:
        params.setdefault("reference_strength", 0.6)
    pid = db.ex("INSERT INTO style_profiles(user_id,name,base_preset,params,reference,created_at) VALUES(?,?,?,?,?,?)",
                (g.user["id"], name, base, db.j(params), db.j(reference), db.now())).lastrowid
    return jsonify({"profile": _profile_json(db.q1("SELECT * FROM style_profiles WHERE id=?", (pid,)))})


@app.delete("/api/profiles/<int:pid>")
@auth
def delete_profile(pid):
    db.ex("UPDATE projects SET profile_id=NULL WHERE profile_id=? AND user_id=?", (pid, g.user["id"]))
    db.ex("DELETE FROM style_profiles WHERE id=? AND user_id=?", (pid, g.user["id"]))
    return jsonify({"ok": True})


# ------------------------------------------------------------------ projects
def _own_project(pid):
    p = db.q1("SELECT * FROM projects WHERE id=? AND user_id=?", (pid, g.user["id"]))
    if not p:
        abort(404)
    return p


def _project_json(p, with_counts=True):
    out = {"id": p["id"], "name": p["name"], "style": p["style"], "profile_id": p["profile_id"],
           "created_at": p["created_at"], "updated_at": p["updated_at"], "expires_at": p["expires_at"]}
    if with_counts:
        rows = db.q("SELECT status, COUNT(*) c FROM images WHERE project_id=? GROUP BY status", (p["id"],))
        counts = {r["status"]: r["c"] for r in rows}
        out["counts"] = counts
        out["total"] = sum(counts.values())
        cover = db.q1("SELECT id, status FROM images WHERE project_id=? ORDER BY (status='done') DESC, id LIMIT 1", (p["id"],))
        out["cover"] = cover["id"] if cover else None
        out["cover_done"] = bool(cover and cover["status"] == "done")
    return out


@app.get("/api/projects")
@auth
def list_projects():
    rows = db.q("SELECT * FROM projects WHERE user_id=? ORDER BY updated_at DESC", (g.user["id"],))
    return jsonify({"projects": [_project_json(r) for r in rows]})


@app.post("/api/projects")
@auth(need="active")
def create_project():
    d = request.get_json(silent=True) or {}
    name = (d.get("name") or "").strip()[:100] or "Untitled"
    style = d.get("style") if d.get("style") in engine.PRESETS else "portrait"
    t = db.now()
    exp = t + PLANS.get(g.user["plan"], PLANS["launch"])["retention_days"] * 86400
    pid = db.ex("INSERT INTO projects(user_id,name,style,created_at,updated_at,expires_at) VALUES(?,?,?,?,?,?)",
                (g.user["id"], name, style, t, t, exp)).lastrowid
    return jsonify({"project": _project_json(_own_project(pid))})


@app.patch("/api/projects/<int:pid>")
@auth
def update_project(pid):
    p = _own_project(pid)
    d = request.get_json(silent=True) or {}
    if d.get("name"):
        db.ex("UPDATE projects SET name=? WHERE id=?", (str(d["name"])[:100], pid))
    if d.get("style") in engine.PRESETS:
        db.ex("UPDATE projects SET style=?, profile_id=NULL WHERE id=?", (d["style"], pid))
    if "profile_id" in d:
        prof = d["profile_id"]
        if prof is None or db.q1("SELECT id FROM style_profiles WHERE id=? AND user_id=?", (prof, g.user["id"])):
            db.ex("UPDATE projects SET profile_id=? WHERE id=?", (prof, pid))
    _touch(p)
    return jsonify({"project": _project_json(_own_project(pid))})


def _touch(p):
    t = db.now()
    db.ex("UPDATE projects SET updated_at=?, expires_at=? WHERE id=?",
          (t, t + PLANS.get(g.user["plan"], PLANS["launch"])["retention_days"] * 86400, p["id"]))


@app.delete("/api/projects/<int:pid>")
@auth
def delete_project(pid):
    p = _own_project(pid)
    storage.delete_prefix(f"u{g.user['id']}/p{p['id']}")
    db.ex("DELETE FROM jobs WHERE image_id IN (SELECT id FROM images WHERE project_id=?)", (pid,))
    db.ex("DELETE FROM projects WHERE id=?", (pid,))
    return jsonify({"ok": True})


def _image_json(r):
    q = db.uj(r["quality"], {})
    return {"id": r["id"], "filename": r["filename"], "format": r["format"], "size": r["size"],
            "width": r["width"], "height": r["height"], "status": r["status"], "flags": q.get("flags", []),
            "score": q.get("score"), "duplicate_of": r["duplicate_of"], "excluded": bool(r["excluded"]),
            "overrides": db.uj(r["overrides"], {}), "report": db.uj(r["report"]), "error": r["error"],
            "out_size": r["out_size"], "updated_at": r["updated_at"]}


@app.get("/api/projects/<int:pid>")
@auth
def get_project(pid):
    p = _own_project(pid)
    rows = db.q("SELECT * FROM images WHERE project_id=? ORDER BY id", (pid,))
    queued = db.q1("""SELECT COUNT(*) c FROM jobs WHERE status IN ('queued','running')
                      AND image_id IN (SELECT id FROM images WHERE project_id=?)""", (pid,))["c"]
    secs = [db.uj(r["report"], {}).get("seconds") for r in rows if r["report"]]
    secs = [x for x in secs if x][-30:]
    avg = sum(secs) / len(secs) if secs else 10.0
    edits_left = sum(1 for r in rows if r["status"] in ("queued", "processing"))
    eta = round(edits_left * avg / max(1, config.WORKERS)) if edits_left else 0
    return jsonify({"project": _project_json(p), "images": [_image_json(r) for r in rows], "pending_jobs": queued,
                    "eta_seconds": eta, "avg_seconds": round(avg, 1)})


@app.post("/api/projects/<int:pid>/images")
@auth(need="active")
def upload(pid):
    p = _own_project(pid)
    plan = PLANS.get(g.user["plan"], PLANS["launch"])
    f = request.files.get("file")
    if not f or not f.filename:
        return err("no_file", "No file")
    fname = os.path.basename(f.filename.replace("\\", "/"))[:200]
    ext = os.path.splitext(fname)[1].lower()
    if ext not in config.ALLOWED_EXT:
        return err("bad_type", "Supported: JPG, PNG, TIFF, WEBP")
    data = f.read()
    n = db.q1("SELECT COUNT(*) c FROM images WHERE project_id=?", (pid,))["c"]
    if n >= plan["max_project_images"]:
        return err("quota_project", "Project image limit reached for your plan", 402)
    if g.user["images_used"] + db.q1("SELECT COUNT(*) c FROM images WHERE user_id=? AND counted=0",
                                      (g.user["id"],))["c"] >= _quota(plan):
        return err("quota_images", f"You reached the {_quota(plan):,} photos of your beta period", 402)
    if _storage_used(g.user["id"]) + len(data) > plan["storage_bytes"]:
        return err("quota_storage", "Storage quota reached", 402)
    # validate it is really an image of a supported type (not just the extension)
    from PIL import Image
    try:
        im = Image.open(io.BytesIO(data))
        if im.format not in engine.imageio.SUPPORTED:
            raise ValueError
        im.verify()
    except Exception:  # noqa: BLE001
        return err("bad_image", "File is not a valid image")
    t = db.now()
    iid = db.ex("""INSERT INTO images(project_id,user_id,filename,size,status,created_at,updated_at)
                   VALUES(?,?,?,?,?,?,?)""", (pid, g.user["id"], fname, len(data), "uploaded", t, t)).lastrowid
    storage.put(storage.image_key(g.user["id"], pid, iid, "original"), data)
    worker.enqueue(iid, g.user["id"], "inspect", g.user["plan"])
    _touch(p)
    return jsonify({"image": _image_json(db.q1("SELECT * FROM images WHERE id=?", (iid,)))})


@app.post("/api/projects/<int:pid>/process")
@auth(need="active")
def process_project(pid):
    """Cull duplicates, then queue every non-excluded image that is not yet edited."""
    p = _own_project(pid)
    d = request.get_json(silent=True) or {}
    skip_dupes = bool(d.get("skip_duplicates", False))
    skip_blurry = bool(d.get("skip_blurry", False))
    _mark_duplicates(pid)
    statuses = ("uploaded", "ready", "failed", "done") if d.get("reprocess_all") else ("uploaded", "ready", "failed")
    rows = db.q(f"SELECT * FROM images WHERE project_id=? AND status IN ({','.join('?' * len(statuses))})",
                (pid, *statuses))
    n = 0
    for r in rows:
        if d.get("reprocess_all") and r["overrides"]:
            ov = db.uj(r["overrides"], {})
            if ov.pop("style", None):
                db.ex("UPDATE images SET overrides=? WHERE id=?", (db.j(ov), r["id"]))
        flags = db.uj(r["quality"], {}).get("flags", [])
        excluded = (skip_dupes and r["duplicate_of"]) or (skip_blurry and "blurry" in flags)
        db.ex("UPDATE images SET excluded=? WHERE id=?", (1 if excluded else 0, r["id"]))
        if excluded:
            continue
        db.ex("UPDATE images SET status='queued', updated_at=? WHERE id=?", (db.now(), r["id"]))
        worker.enqueue(r["id"], g.user["id"], "edit", g.user["plan"])
        n += 1
    _touch(p)
    return jsonify({"queued": n})


def _mark_duplicates(pid):
    from engine import quality
    rows = db.q("SELECT id, hash, quality FROM images WHERE project_id=? AND hash IS NOT NULL", (pid,))
    items = [(r["id"], r["hash"], db.uj(r["quality"], {}).get("score", 0)) for r in rows]
    dup = quality.group_duplicates(items)
    db.ex("UPDATE images SET duplicate_of=NULL WHERE project_id=?", (pid,))
    for iid, best in dup.items():
        db.ex("UPDATE images SET duplicate_of=? WHERE id=?", (best, iid))


@app.post("/api/projects/<int:pid>/cull")
@auth
def cull(pid):
    _own_project(pid)
    _mark_duplicates(pid)
    return get_project(pid)


@app.get("/api/projects/<int:pid>/download")
@auth
def download_project(pid):
    p = _own_project(pid)
    rows = db.q("SELECT * FROM images WHERE project_id=? AND status='done' ORDER BY id", (pid,))
    if not rows:
        return err("nothing", "No edited photos yet", 404)

    def generate():
        buf = _ZipStream()
        used = set()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED, allowZip64=True) as z:
            for r in rows:
                name = r["filename"]
                base, ext = os.path.splitext(name)
                i = 1
                while name.lower() in used:
                    name = f"{base}_{i}{ext}"
                    i += 1
                used.add(name.lower())
                z.writestr(name, storage.get(storage.image_key(r["user_id"], pid, r["id"], "edited")))
                yield buf.pop()
        yield buf.pop()

    return Response(generate(), mimetype="application/zip",
                    headers={"Content-Disposition": _disposition(f"{p['name']}_edited.zip", "project_edited.zip")})


def _disposition(name, ascii_fallback):
    """RFC 6266 header that works for Hebrew names: ASCII fallback + UTF-8 encoded real name.
    (HTTP headers must be latin-1; raw Hebrew crashes real WSGI servers.)"""
    name = re.sub(r'[\x00-\x1f"\\/]+', "_", name)
    ascii_name = re.sub(r"[^A-Za-z0-9._-]+", "_", name).strip("_.") or ascii_fallback
    if not re.search(r"[A-Za-z0-9]", ascii_name.rsplit(".", 1)[0]):
        ascii_name = ascii_fallback
    return f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{_urlq(name)}"


class _ZipStream(io.RawIOBase):
    def __init__(self):
        self._chunks, self._pos = [], 0

    def writable(self):
        return True

    def write(self, b):
        self._chunks.append(bytes(b))
        self._pos += len(b)
        return len(b)

    def tell(self):
        return self._pos

    def flush(self):
        pass

    def pop(self):
        out = b"".join(self._chunks)
        self._chunks = []
        return out


# ------------------------------------------------------------------ single images
def _own_image(iid):
    r = db.q1("SELECT * FROM images WHERE id=? AND user_id=?", (iid, g.user["id"]))
    if not r:
        abort(404)
    return r


MIME = {"JPEG": "image/jpeg", "PNG": "image/png", "TIFF": "image/tiff", "WEBP": "image/webp"}


@app.get("/api/images/<int:iid>/<kind>")
@auth
def image_file(iid, kind):
    r = _own_image(iid)
    if kind not in ("thumb", "thumb_after", "before", "after", "edited", "original"):
        abort(404)
    key = storage.image_key(r["user_id"], r["project_id"], r["id"], kind)
    if not storage.exists(key):
        abort(404)
    data = storage.get(key)
    if kind in ("edited", "original"):
        mime = MIME.get(r["format"], "application/octet-stream")
        base, ext = os.path.splitext(r["filename"])
        name = r["filename"] if kind == "edited" else f"{base}_original{ext}"
        return Response(data, mimetype=mime, headers={"Content-Disposition": _disposition(name, "photo" + ext)})
    return Response(data, mimetype="image/jpeg", headers={"Cache-Control": "private, max-age=300"})


def _urlq(s):
    from urllib.parse import quote
    return quote(s)


@app.post("/api/images/<int:iid>/reedit")
@auth(need="active")
def reedit(iid):
    r = _own_image(iid)
    d = request.get_json(silent=True) or {}
    ov = {}
    for k, (lo, hi) in engine.ADJUSTABLE.items():
        v = (d.get("overrides") or {}).get(k)
        if v is not None:
            try:
                ov[k] = max(lo, min(hi, float(v)))
            except (TypeError, ValueError):
                pass
    if d.get("style") in engine.PRESETS:
        ov["style"] = d["style"]          # re-edit this one photo in a different style
    db.ex("UPDATE images SET overrides=?, status='queued', excluded=0, updated_at=? WHERE id=?",
          (db.j(ov), db.now(), iid))
    worker.enqueue(iid, g.user["id"], "edit", g.user["plan"])
    return jsonify({"image": _image_json(db.q1("SELECT * FROM images WHERE id=?", (iid,)))})


REPORT_REASONS = {"exposure", "white_balance", "skin", "colors", "noise", "sharpness", "too_strong", "too_weak", "other"}


@app.post("/api/images/<int:iid>/report")
@auth
def report_image(iid):
    """Photographer flags an edit that didn't work. Only the numbers are shared with the team,
    unless the photographer explicitly allows viewing this single photo."""
    r = _own_image(iid)
    d = request.get_json(silent=True) or {}
    reasons = [x for x in (d.get("reasons") or []) if x in REPORT_REASONS]
    comment = (d.get("comment") or "").strip()[:2000]
    if not reasons and not comment:
        return err("empty", "Choose what went wrong or add a comment")
    if rate_limited("report:%d" % g.user["id"], 100, 3600):
        return err("rate_limited", "Too many reports", 429)
    p = db.q1("SELECT style FROM projects WHERE id=?", (r["project_id"],))
    ov = db.uj(r["overrides"], {})
    db.ex("""INSERT INTO edit_reports(image_id,user_id,project_id,filename,reasons,comment,share_image,style,overrides,
             analysis,report,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
          (iid, g.user["id"], r["project_id"], r["filename"], db.j(reasons), comment, 1 if d.get("share_image") is True else 0,
           ov.get("style") or (p["style"] if p else None), r["overrides"], r["analysis"], r["report"], db.now()))
    return jsonify({"ok": True})


@app.delete("/api/images/<int:iid>")
@auth
def delete_image(iid):
    r = _own_image(iid)
    storage.delete_prefix(f"u{r['user_id']}/p{r['project_id']}/i{r['id']}")
    db.ex("DELETE FROM jobs WHERE image_id=?", (iid,))
    db.ex("DELETE FROM images WHERE id=?", (iid,))
    return jsonify({"ok": True})


@app.get("/api/health")
def health():
    q = db.q1("SELECT COUNT(*) c FROM jobs WHERE status IN ('queued','running')")["c"]
    return jsonify({"ok": True, "engine": engine.ENGINE_VERSION, "queue": q})


# ------------------------------------------------------------------ web app
@app.get("/")
@app.get("/app")
def index():
    return send_from_directory(STATIC, "index.html")


@app.get("/static/<path:path>")
def static_files(path):
    return send_from_directory(STATIC, path)


@app.errorhandler(404)
def not_found(e):
    if request.path.startswith("/api/"):
        return err("not_found", "Not found", 404)
    return send_from_directory(STATIC, "index.html")


@app.errorhandler(413)
def too_large(e):
    return err("too_large", f"File larger than {config.MAX_UPLOAD_MB}MB", 413)


from .admin import bp as admin_bp  # noqa: E402
app.register_blueprint(admin_bp)


def create_app():
    db.init()
    return app
