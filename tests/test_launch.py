"""Launch program: strict 10 seats under real concurrency, verification, anti-abuse, admin."""
import io
import os
import threading
import multiprocessing as mp

import pytest
from werkzeug.security import generate_password_hash

from server import app as appmod, db, launch, config
from conftest import verify_via_outbox

SAMPLE_PNG = os.path.join(os.path.dirname(__file__), "samples", "graphic_alpha.png")


@pytest.fixture()
def flask_app():
    a = appmod.create_app()
    a.testing = True
    db.reset_for_tests()
    appmod._attempts.clear()
    return a


class C:
    def __init__(self, a, ip="10.0.0.1"):
        self.c, self.csrf, self.ip = a.test_client(), None, ip

    def req(self, m, url, **kw):
        h = kw.pop("headers", {})
        if self.csrf:
            h["X-CSRF-Token"] = self.csrf
        return getattr(self.c, m)(url, headers=h, environ_base={"REMOTE_ADDR": self.ip}, **kw)

    def register(self, email, name="Photographer", **extra):
        r = self.req("post", "/api/auth/register", json={"email": email, "password": "password123", "name": name, **extra})
        if r.status_code == 200:
            self.csrf = r.json["csrf"]
        return r

    def login(self, email):
        r = self.req("post", "/api/auth/login", json={"email": email, "password": "password123"})
        if r.status_code == 200:
            self.csrf = r.json["csrf"]
        return r


def make_admin(a):
    t = db.now()
    db.ex("""INSERT INTO users(email,email_norm,name,pw_hash,plan,lang,status,is_admin,verified_at,period_start,created_at)
             VALUES('boss@studio.test','boss@studio.test','Amir',?,'studio','he','active',1,?,?,?)""",
          (generate_password_hash("password123"), t, t, t))
    c = C(a, "10.9.9.9")
    assert c.login("boss@studio.test").status_code == 200
    return c


# ------------------------------------------------------------------ the 10 seats
def test_exactly_ten_seats_with_40_simultaneous_signups(flask_app):
    assert flask_app.test_client().get("/api/launch").json == {
        "total": 10, "taken": 0, "remaining": 10, "open": True, "trial_days": config.TRIAL_DAYS, "paid_plans_enabled": False}
    results, barrier = [], threading.Barrier(40)

    def go(i):
        c = C(flask_app, f"10.1.0.{i}")
        barrier.wait()                       # all 40 fire at the same instant
        results.append(c.register(f"p{i}@studio.test").status_code)

    ts = [threading.Thread(target=go, args=(i,)) for i in range(40)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert results.count(200) == 10, results
    assert results.count(409) == 30
    seats = db.q("SELECT seat_no, user_id FROM seats WHERE kind='public'")
    assert len(seats) == 10 and len({s["user_id"] for s in seats}) == 10 and all(s["user_id"] for s in seats)
    assert db.q1("SELECT COUNT(*) c FROM users WHERE is_admin=0")["c"] == 10
    st = flask_app.test_client().get("/api/launch").json
    assert st["remaining"] == 0 and st["open"] is False


def _proc_register(start, idx, out):
    db._local.conn = None                    # each process gets its own SQLite connection
    start.wait()
    ok = 0
    for k in range(5):
        try:
            launch.register(f"proc{idx}_{k}@studio.test", "P", "x", "he", f"10.2.{idx}.{k}")
            ok += 1
        except launch.LaunchError:
            pass
    out.put(ok)


def test_exactly_ten_seats_across_processes(flask_app):
    """Separate OS processes = what happens with several web-server workers."""
    ctx = mp.get_context("fork")
    start, out = ctx.Event(), ctx.Queue()
    ps = [ctx.Process(target=_proc_register, args=(start, i, out)) for i in range(8)]
    [p.start() for p in ps]
    start.set()
    [p.join(60) for p in ps]
    total = sum(out.get() for _ in ps)
    assert total == 10
    rows = db.q("SELECT user_id FROM seats WHERE kind='public'")
    assert len({r["user_id"] for r in rows}) == 10 and None not in {r["user_id"] for r in rows}


# ------------------------------------------------------------------ verification & access
def test_verification_gates_access_and_starts_free_period(flask_app):
    c = C(flask_app)
    r = c.register("new@studio.test")
    assert r.status_code == 200 and r.json["user"]["state"] == "pending"
    assert c.req("post", "/api/projects", json={"name": "x"}).json["error"] == "not_verified"
    assert c.req("get", "/api/projects").status_code == 403
    assert c.req("post", "/api/auth/resend").status_code == 200
    verify_via_outbox(c.c, "new@studio.test")
    me = c.req("get", "/api/me").json["user"]
    assert me["state"] == "active" and me["plan"] == "launch"
    assert abs(me["trial_ends_at"] - (db.now() + config.TRIAL_DAYS * 86400)) < 60
    assert db.q1("SELECT reserved_until FROM seats WHERE user_id=?", (me["id"],))["reserved_until"] is None
    assert c.req("post", "/api/projects", json={"name": "x"}).status_code == 200
    # an old/used token cannot be replayed
    tok = db.q1("SELECT link FROM outbox ORDER BY id DESC LIMIT 1")["link"].split("token=")[1]
    assert flask_app.test_client().get(f"/api/auth/verify?token={tok}").status_code == 400
    # free period over -> read-only, never charged
    pid = c.req("get", "/api/projects").json["projects"][0]["id"]
    db.ex("UPDATE users SET trial_ends_at=? WHERE id=?", (db.now() - 10, me["id"]))
    assert c.req("get", "/api/me").json["user"]["state"] == "expired"
    assert c.req("get", f"/api/projects/{pid}").status_code == 200          # can still view
    r = c.req("post", f"/api/projects/{pid}/images", data={"file": (open(SAMPLE_PNG, "rb"), "a.png")},
              content_type="multipart/form-data")
    assert r.status_code == 403 and r.json["error"] == "trial_ended"
    assert db.q1("SELECT COUNT(*) c FROM billing_events")["c"] == 0


def test_unverified_hold_expires_and_seat_returns(flask_app):
    for i in range(10):
        assert C(flask_app, f"10.3.0.{i}").register(f"h{i}@studio.test").status_code == 200
    assert flask_app.test_client().get("/api/launch").json["remaining"] == 0
    uid = db.q1("SELECT id FROM users WHERE email='h3@studio.test'")["id"]
    db.ex("UPDATE seats SET reserved_until=? WHERE user_id=?", (db.now() - 1, uid))
    assert flask_app.test_client().get("/api/launch").json["remaining"] == 1
    assert db.q1("SELECT 1 FROM users WHERE id=?", (uid,)) is None
    assert C(flask_app, "10.3.1.1").register("late@studio.test").status_code == 200


# ------------------------------------------------------------------ anti-abuse
def test_duplicates_disposable_honeypot_and_ip_limit(flask_app):
    assert C(flask_app, "10.4.0.1").register("Dana.Levi+wed@gmail.com").status_code == 200
    for dup in ("dana.levi@gmail.com", "DANALEVI@googlemail.com", "d.a.n.a.levi+x@gmail.com"):
        r = C(flask_app, "10.4.0.2").register(dup)
        assert r.status_code == 409 and r.json["error"] == "email_taken", dup
    assert C(flask_app, "10.4.0.3").register("x@mailinator.com").json["error"] == "disposable_email"
    assert C(flask_app, "10.4.0.4").register("bot@studio.test", website="http://spam").status_code == 400
    old = config.SIGNUPS_PER_IP_DAY
    config.SIGNUPS_PER_IP_DAY = 2
    try:
        same = "10.4.9.9"
        assert C(flask_app, same).register("a1@studio.test").status_code == 200
        assert C(flask_app, same).register("a2@studio.test").status_code == 200
        r = C(flask_app, same).register("a3@studio.test")
        assert r.status_code == 429 and r.json["error"] == "ip_limited"
    finally:
        config.SIGNUPS_PER_IP_DAY = old
    # failed attempts never consume a seat
    assert db.q1("SELECT COUNT(*) c FROM seats WHERE user_id IS NOT NULL")["c"] == 3


# ------------------------------------------------------------------ full launch, waitlist, admin
def test_waitlist_invites_and_admin_controls(flask_app):
    members = []
    for i in range(10):
        c = C(flask_app, f"10.5.0.{i}")
        assert c.register(f"m{i}@studio.test").status_code == 200
        verify_via_outbox(c.c, f"m{i}@studio.test")
        members.append(c)
    r = C(flask_app, "10.5.1.1").register("eleven@studio.test")
    assert r.status_code == 409 and r.json["error"] == "launch_full" and r.json["launch"]["remaining"] == 0
    assert flask_app.test_client().post("/api/waitlist", json={"email": "eleven@studio.test", "name": "Eleven"}).status_code == 200

    # non-admins cannot touch admin endpoints
    assert members[0].req("get", "/api/admin/overview").status_code == 403
    admin = make_admin(flask_app)
    ov = admin.req("get", "/api/admin/overview").json
    assert ov["totals"]["members"] == 10 and ov["totals"]["active"] == 10 and ov["totals"]["waitlist"] == 1
    assert ov["launch"]["remaining"] == 0                       # the admin account takes no seat

    # grant access to someone on the waitlist: dedicated extra seat, public counter untouched
    link = admin.req("post", "/api/admin/invite", json={"email": "eleven@studio.test"}).json["link"]
    token = link.split("invite=")[1].split("&")[0]
    assert C(flask_app, "10.5.2.1").register("someone.else@studio.test", invite=token).json["error"] == "invite_email"
    inv = C(flask_app, "10.5.2.2")
    assert inv.register("eleven@studio.test", invite=token).status_code == 200
    assert C(flask_app, "10.5.2.3").register("again@studio.test", invite=token).json["error"] == "bad_invite"
    assert flask_app.test_client().get("/api/launch").json["remaining"] == 0

    # grant access by hand (could not receive the e-mail)
    uid11 = db.q1("SELECT id FROM users WHERE email='eleven@studio.test'")["id"]
    assert admin.req("post", f"/api/admin/users/{uid11}/verify").status_code == 200
    assert inv.req("get", "/api/me").json["user"]["state"] == "active"

    # extend a free period
    uid0 = db.q1("SELECT id, trial_ends_at FROM users WHERE email='m0@studio.test'")
    r = admin.req("post", f"/api/admin/users/{uid0['id']}/extend", json={"days": 30})
    assert abs(r.json["trial_ends_at"] - uid0["trial_ends_at"] - 30 * 86400) < 2

    # cancel: logged out, cannot log back in, seat returns to the public pool
    assert admin.req("post", f"/api/admin/users/{uid0['id']}/cancel", json={"release_seat": True}).status_code == 200
    assert members[0].req("get", "/api/projects").status_code == 401
    assert members[0].login("m0@studio.test").json["error"] == "cancelled"
    assert flask_app.test_client().get("/api/launch").json["remaining"] == 1
    # reactivate takes the free public seat again
    assert admin.req("post", f"/api/admin/users/{uid0['id']}/reactivate").status_code == 200
    assert members[0].login("m0@studio.test").status_code == 200
    assert flask_app.test_client().get("/api/launch").json["remaining"] == 0

    # feedback reaches the admin
    assert members[1].req("post", "/api/feedback", json={"rating": 5, "message": "העריכה של החתונה מעולה"}).status_code == 200
    ov = admin.req("get", "/api/admin/overview").json
    assert ov["feedback"][0]["rating"] == 5 and ov["totals"]["feedback"] == 1
    assert {a["action"] for a in ov["audit"]} >= {"invite", "grant_access", "extend", "cancel", "reactivate"}
    assert any(o["link"] for o in ov["outbox"])                  # verification links visible without SMTP

    # delete a member entirely
    uid9 = db.q1("SELECT id FROM users WHERE email='m9@studio.test'")["id"]
    assert admin.req("delete", f"/api/admin/users/{uid9}").status_code == 200
    assert db.q1("SELECT 1 FROM users WHERE id=?", (uid9,)) is None
    assert flask_app.test_client().get("/api/launch").json["remaining"] == 1


# ------------------------------------------------------------------ password reset
def test_password_reset_is_secure(flask_app):
    c = C(flask_app, "10.6.0.1")
    c.register("reset@studio.test")
    verify_via_outbox(c.c, "reset@studio.test")
    assert c.req("get", "/api/projects").status_code == 200
    anon = flask_app.test_client()
    n0 = db.q1("SELECT COUNT(*) c FROM outbox")["c"]
    # unknown e-mail: same answer, nothing sent (no account enumeration)
    r = anon.post("/api/auth/forgot", json={"email": "nobody@studio.test"})
    assert r.status_code == 200 and r.json == {"ok": True}
    assert db.q1("SELECT COUNT(*) c FROM outbox")["c"] == n0
    assert anon.post("/api/auth/forgot", json={"email": "RESET@studio.test"}).json == {"ok": True}
    link = db.q1("SELECT link FROM outbox WHERE link LIKE '%reset%' ORDER BY id DESC LIMIT 1")["link"]
    token = link.split("token=")[1]
    assert anon.post("/api/auth/reset", json={"token": token, "password": "short"}).json["error"] == "weak_password"
    assert anon.post("/api/auth/reset", json={"token": "forged", "password": "newpassword1"}).json["error"] == "bad_token"
    assert anon.post("/api/auth/reset", json={"token": token, "password": "newpassword1"}).status_code == 200
    # logged out everywhere, old password dead, new one works, link single-use
    assert c.req("get", "/api/projects").status_code == 401
    assert c.login("reset@studio.test").status_code == 401
    r = c.req("post", "/api/auth/login", json={"email": "reset@studio.test", "password": "newpassword1"})
    assert r.status_code == 200
    assert anon.post("/api/auth/reset", json={"token": token, "password": "another123"}).json["error"] == "bad_token"
    # expired link
    anon.post("/api/auth/forgot", json={"email": "reset@studio.test"})
    tok2 = db.q1("SELECT link FROM outbox WHERE link LIKE '%reset%' ORDER BY id DESC LIMIT 1")["link"].split("token=")[1]
    db.ex("UPDATE email_tokens SET expires=? WHERE purpose='reset'", (db.now() - 1,))
    assert anon.post("/api/auth/reset", json={"token": tok2, "password": "another123"}).json["error"] == "bad_token"
    # tokens are stored hashed, never in clear text
    assert db.q1("SELECT COUNT(*) c FROM email_tokens WHERE token_hash=?", (tok2,))["c"] == 0


# ------------------------------------------------------------------ first-time setup (no shell needed)
def test_first_visit_admin_setup(flask_app):
    db.ex("DELETE FROM users")                                   # a brand-new install: no admin yet
    anon = C(flask_app, "10.7.0.1")
    assert anon.req("get", "/api/setup").json == {"needed": True, "open": True}
    r = anon.register("early@studio.test")
    assert r.status_code == 503 and r.json["error"] == "setup_pending"     # photographers wait for setup
    assert anon.req("post", "/api/setup", json={"name": "A", "email": "a@studio.test", "password": "short"}).json["error"] == "weak_password"
    r = anon.req("post", "/api/setup", json={"name": "אמיר", "email": "amir@studio.test", "password": "Strong-Pass-2026!"})
    assert r.status_code == 200 and r.json["user"]["is_admin"] is True
    anon.csrf = r.json["csrf"]
    assert anon.req("get", "/api/admin/overview").status_code == 200
    # closes for good: nobody can create a second admin
    other = C(flask_app, "10.7.0.2")
    r = other.req("post", "/api/setup", json={"name": "X", "email": "x@studio.test", "password": "Another-Pass-2026"})
    assert r.status_code == 403 and r.json["error"] == "setup_closed"
    assert other.req("get", "/api/setup").json["needed"] is False
    assert other.register("now@studio.test").status_code == 200           # sign-up opens after setup
    assert flask_app.test_client().get("/api/launch").json["taken"] == 1    # admin took no seat


def test_setup_window_expires(flask_app):
    db.ex("DELETE FROM users")
    db.ex("UPDATE settings SET value=? WHERE key='installed_at'", (str(db.now() - 4 * 3600),))
    anon = C(flask_app, "10.7.1.1")
    assert anon.req("get", "/api/setup").json == {"needed": True, "open": False}
    r = anon.req("post", "/api/setup", json={"name": "late", "email": "late@studio.test", "password": "Strong-Pass-2026!"})
    assert r.status_code == 403 and r.json["error"] == "setup_closed"
