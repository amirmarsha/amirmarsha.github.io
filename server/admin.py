"""Admin API: manage the founding photographers, their usage, the waitlist and outgoing mail."""
from flask import Blueprint, jsonify, request, g

from . import db, storage, launch, config
from .launch import LaunchError, user_state

bp = Blueprint("admin", __name__, url_prefix="/api/admin")


def _app():
    from . import app as appmod
    return appmod


def _audit(action, target=None, detail=None):
    db.ex("INSERT INTO audit_log(admin_id,action,target_user_id,detail,created_at) VALUES(?,?,?,?,?)",
          (g.user["id"], action, target, db.j(detail), db.now()))


def admin_route(rule, **opts):
    def deco(fn):
        return bp.route(rule, **opts)(_app().auth(need="admin")(fn))
    return deco


def _users():
    rows = db.q("""
      SELECT u.*, s.seat_no, s.kind AS seat_kind, s.reserved_until,
        (SELECT COUNT(*) FROM projects p WHERE p.user_id=u.id) AS projects,
        (SELECT COUNT(*) FROM images i WHERE i.user_id=u.id) AS images_uploaded,
        (SELECT COALESCE(SUM(size+out_size),0) FROM images i WHERE i.user_id=u.id) AS storage_used,
        (SELECT COUNT(*) FROM feedback f WHERE f.user_id=u.id) AS feedback_count
      FROM users u LEFT JOIN seats s ON s.user_id=u.id ORDER BY u.is_admin DESC, u.created_at""")
    out = []
    for r in rows:
        out.append({"id": r["id"], "name": r["name"], "email": r["email"], "state": user_state(r),
                    "is_admin": bool(r["is_admin"]), "seat_no": r["seat_no"], "seat_kind": r["seat_kind"],
                    "hold_until": r["reserved_until"], "created_at": r["created_at"], "verified_at": r["verified_at"],
                    "trial_ends_at": r["trial_ends_at"], "last_active_at": r["last_active_at"],
                    "images_used": r["images_used"], "images_total": r["images_total"],
                    "images_uploaded": r["images_uploaded"], "projects": r["projects"],
                    "storage_used": r["storage_used"], "feedback_count": r["feedback_count"], "plan": r["plan"]})
    return out


@admin_route("/overview", methods=["GET"])
def overview():
    st = launch.status()
    users = _users()
    seats = [dict(r) | {"user_name": r["name"], "user_email": r["email"]} for r in db.q(
        """SELECT s.seat_no, s.kind, s.user_id, s.reserved_email, s.reserved_until, s.claimed_at, u.name, u.email, u.status
           FROM seats s LEFT JOIN users u ON u.id=s.user_id ORDER BY s.kind DESC, s.seat_no""")]
    for s_ in seats:
        s_.pop("name", None), s_.pop("email", None)
    waitlist = [dict(r) for r in db.q("SELECT id,email,name,created_at,invited_at FROM waitlist ORDER BY id")]
    fb = [dict(r) for r in db.q("""SELECT f.id,f.rating,f.message,f.page,f.created_at,u.name,u.email FROM feedback f
                                   LEFT JOIN users u ON u.id=f.user_id ORDER BY f.id DESC LIMIT 200""")]
    outbox = [dict(r) for r in db.q("""SELECT id,to_email,subject,link,status,error,created_at,sent_at FROM outbox
                                       ORDER BY id DESC LIMIT 100""")]
    audit = [dict(r) for r in db.q("""SELECT a.action,a.detail,a.created_at,u.email AS target FROM audit_log a
                                      LEFT JOIN users u ON u.id=a.target_user_id ORDER BY a.id DESC LIMIT 100""")]
    reports = []
    for r in db.q("""SELECT e.*, u.name, u.email FROM edit_reports e LEFT JOIN users u ON u.id=e.user_id
                     ORDER BY e.status='resolved', e.id DESC LIMIT 300"""):
        a, rp = db.uj(r["analysis"], {}), db.uj(r["report"], {})
        reports.append({"id": r["id"], "user": r["name"], "email": r["email"], "filename": r["filename"],
                        "reasons": db.uj(r["reasons"], []), "comment": r["comment"], "share_image": bool(r["share_image"]),
                        "style": r["style"], "status": r["status"], "created_at": r["created_at"],
                        "numbers": {"exposure_ev": rp.get("exposure_ev"), "wb": rp.get("white_balance_gains"),
                                    "metering": rp.get("metering"), "noise": a.get("noise_sigma"), "median_L": a.get("median_L"),
                                    "faces": a.get("faces"), "skin": a.get("skin_fraction"), "size": [a.get("width"), a.get("height")]}})
    members = [u for u in users if not u["is_admin"]]
    totals = {"members": len(members), "active": sum(u["state"] == "active" for u in members),
              "pending": sum(u["state"] == "pending" for u in members),
              "expired": sum(u["state"] == "expired" for u in members),
              "cancelled": sum(u["state"] == "cancelled" for u in members),
              "images_edited": sum(u["images_total"] for u in members),
              "storage_used": sum(u["storage_used"] for u in members),
              "waitlist": len(waitlist), "feedback": len(fb),
              "reports_open": sum(r["status"] == "open" for r in reports),
              "queue": db.q1("SELECT COUNT(*) c FROM jobs WHERE status IN ('queued','running')")["c"]}
    return jsonify({"launch": st, "totals": totals, "users": users, "seats": seats, "waitlist": waitlist, "reports": reports,
                    "beta_quota": 1000,
                    "feedback": fb, "outbox": outbox, "audit": audit, "smtp": bool(config.SMTP_HOST),
                    "trial_days": config.TRIAL_DAYS})


def _target(uid):
    u = db.q1("SELECT * FROM users WHERE id=?", (uid,))
    if not u:
        return None, (jsonify({"error": "not_found", "message": "User not found"}), 404)
    if u["is_admin"] and u["id"] != g.user["id"]:
        pass
    return u, None


@admin_route("/users/<int:uid>/extend", methods=["POST"])
def extend(uid):
    u, e = _target(uid)
    if e:
        return e
    days = int((request.get_json(silent=True) or {}).get("days") or 30)
    days = max(1, min(365, days))
    base = max(u["trial_ends_at"] or 0, db.now())
    db.ex("UPDATE users SET trial_ends_at=? WHERE id=?", (base + days * 86400, uid))
    _audit("extend", uid, {"days": days})
    return jsonify({"ok": True, "trial_ends_at": base + days * 86400})


@admin_route("/users/<int:uid>/reset-quota", methods=["POST"])
def reset_quota(uid):
    """For testing: give the photographer their full beta quota back (lifetime total is kept)."""
    u, e = _target(uid)
    if e:
        return e
    db.ex("UPDATE users SET images_used=0, period_start=? WHERE id=?", (db.now(), uid))
    _audit("reset_quota", uid, {"was": u["images_used"]})
    return jsonify({"ok": True})


@admin_route("/reports/<int:rid>/<kind>", methods=["GET"])
def report_image_view(rid, kind):
    """Admin may view a reported photo ONLY if its owner explicitly shared it."""
    from flask import Response
    rep = db.q1("SELECT * FROM edit_reports WHERE id=?", (rid,))
    if not rep or not rep["share_image"] or kind not in ("before", "after"):
        return jsonify({"error": "not_shared", "message": "The photographer did not share this photo"}), 403
    img = db.q1("SELECT * FROM images WHERE id=? AND user_id=?", (rep["image_id"], rep["user_id"]))
    key = storage.image_key(rep["user_id"], rep["project_id"], rep["image_id"], kind) if img else None
    if not key or not storage.exists(key):
        return jsonify({"error": "gone", "message": "The photo was deleted by its owner"}), 404
    _audit("view_shared_report", rep["user_id"], {"report": rid, "kind": kind})
    return Response(storage.get(key), mimetype="image/jpeg", headers={"Cache-Control": "no-store"})


@admin_route("/reports/<int:rid>/resolve", methods=["POST"])
def resolve_report(rid):
    db.ex("UPDATE edit_reports SET status='resolved' WHERE id=?", (rid,))
    return jsonify({"ok": True})


@admin_route("/users/<int:uid>/verify", methods=["POST"])
def manual_verify(uid):
    """Grant access: activate an account by hand (e.g. the person could not receive the e-mail)."""
    u, e = _target(uid)
    if e:
        return e
    with db.tx() as conn:
        activate_with_seat(conn, uid)
    _audit("grant_access", uid)
    return jsonify({"ok": True})


def activate_with_seat(conn, uid):
    has = conn.execute("SELECT seat_no FROM seats WHERE user_id=?", (uid,)).fetchone()
    if not has:
        free = conn.execute("SELECT seat_no FROM seats WHERE kind='public' AND user_id IS NULL ORDER BY seat_no LIMIT 1").fetchone()
        if free:
            conn.execute("UPDATE seats SET user_id=?, claimed_at=? WHERE seat_no=? AND user_id IS NULL",
                         (uid, db.now(), free["seat_no"]))
        else:   # all public seats taken: the admin explicitly grants an extra seat
            conn.execute("INSERT INTO seats(kind,user_id,claimed_at,created_at) VALUES('granted',?,?,?)",
                         (uid, db.now(), db.now()))
    conn.execute("UPDATE users SET status='active', cancelled_at=NULL WHERE id=?", (uid,))
    launch.activate(uid, conn)


@admin_route("/users/<int:uid>/cancel", methods=["POST"])
def cancel(uid):
    u, e = _target(uid)
    if e:
        return e
    if u["is_admin"]:
        return jsonify({"error": "forbidden", "message": "Admins cannot be cancelled"}), 400
    release = (request.get_json(silent=True) or {}).get("release_seat", True)
    with db.tx() as conn:
        conn.execute("UPDATE users SET status='cancelled', cancelled_at=? WHERE id=?", (db.now(), uid))
        conn.execute("DELETE FROM sessions WHERE user_id=?", (uid,))
        conn.execute("UPDATE jobs SET status='cancelled' WHERE user_id=? AND status='queued'", (uid,))
        if release:
            conn.execute("UPDATE seats SET user_id=NULL, reserved_until=NULL, claimed_at=NULL WHERE user_id=? AND kind='public'", (uid,))
            conn.execute("DELETE FROM seats WHERE user_id=? AND kind='granted'", (uid,))
    _audit("cancel", uid, {"release_seat": bool(release)})
    return jsonify({"ok": True})


@admin_route("/users/<int:uid>/reactivate", methods=["POST"])
def reactivate(uid):
    u, e = _target(uid)
    if e:
        return e
    with db.tx() as conn:
        activate_with_seat(conn, uid)
    _audit("reactivate", uid)
    return jsonify({"ok": True})


@admin_route("/users/<int:uid>", methods=["DELETE"])
def delete_user(uid):
    u, e = _target(uid)
    if e:
        return e
    if u["is_admin"]:
        return jsonify({"error": "forbidden", "message": "Admins cannot be deleted here"}), 400
    storage.delete_prefix(f"u{uid}")
    db.ex("DELETE FROM jobs WHERE user_id=?", (uid,))
    db.ex("DELETE FROM images WHERE user_id=?", (uid,))
    db.ex("DELETE FROM seats WHERE user_id=? AND kind='granted'", (uid,))
    db.ex("DELETE FROM users WHERE id=?", (uid,))
    _audit("delete", None, {"email": u["email"]})
    return jsonify({"ok": True})


@admin_route("/invite", methods=["POST"])
def invite():
    d = request.get_json(silent=True) or {}
    try:
        link = launch.create_invite(d.get("email", ""), _app().base_url(), d.get("lang", "he"))
    except LaunchError as ex:
        return jsonify({"error": ex.code, "message": ex.message}), ex.status
    _audit("invite", None, {"email": d.get("email")})
    return jsonify({"ok": True, "link": link})


@admin_route("/waitlist/<int:wid>", methods=["DELETE"])
def waitlist_delete(wid):
    db.ex("DELETE FROM waitlist WHERE id=?", (wid,))
    return jsonify({"ok": True})


@admin_route("/seats/<int:seat_no>", methods=["DELETE"])
def revoke_invite(seat_no):
    """Withdraw an unused invitation (granted seat that nobody claimed yet)."""
    db.ex("DELETE FROM seats WHERE seat_no=? AND kind='granted' AND user_id IS NULL", (seat_no,))
    _audit("revoke_invite", None, {"seat": seat_no})
    return jsonify({"ok": True})
