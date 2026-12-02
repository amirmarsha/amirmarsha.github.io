"""BETA program: full-quality engine, 1,000-photo quota, reports with privacy, re-edit styles, batches."""
import io
import os

import numpy as np
import pytest
from PIL import Image
from werkzeug.security import generate_password_hash

import engine
from server import app as appmod, db, worker
from conftest import verify_via_outbox, SAMPLES


def drain():
    while worker.run_one("t"):
        pass


@pytest.fixture()
def flask_app():
    a = appmod.create_app()
    a.testing = True
    db.reset_for_tests()
    appmod._attempts.clear()
    return a


class C:
    def __init__(self, a, ip):
        self.c, self.csrf, self.ip = a.test_client(), None, ip

    def req(self, m, url, **kw):
        h = kw.pop("headers", {})
        if self.csrf:
            h["X-CSRF-Token"] = self.csrf
        return getattr(self.c, m)(url, headers=h, environ_base={"REMOTE_ADDR": self.ip}, **kw)

    def join(self, email):
        r = self.req("post", "/api/auth/register", json={"email": email, "password": "password123", "name": "צלם"})
        assert r.status_code == 200, r.json
        self.csrf = r.json["csrf"]
        verify_via_outbox(self.c, email)
        return self

    def project(self, style="wedding"):
        return self.req("post", "/api/projects", json={"name": "בדיקה", "style": style}).json["project"]["id"]

    def upload(self, pid, name, data):
        return self.req("post", f"/api/projects/{pid}/images", data={"file": (io.BytesIO(data), name)},
                        content_type="multipart/form-data")


def admin(a):
    t = db.now()
    db.ex("""INSERT INTO users(email,email_norm,name,pw_hash,plan,lang,status,is_admin,verified_at,period_start,created_at)
             VALUES('boss@studio.test','boss@studio.test','Amir',?,'studio','he','active',1,?,?,?)""",
          (generate_password_hash("password123"), t, t, t))
    c = C(a, "10.9.9.9")
    r = c.req("post", "/api/auth/login", json={"email": "boss@studio.test", "password": "password123"})
    c.csrf = r.json["csrf"]
    return c


def sample(name):
    return open(os.path.join(SAMPLES, name), "rb").read()


# ------------------------------------------------------------------ quality
def test_beta_output_is_byte_identical_to_the_full_engine(flask_app):
    """Proof that beta gets the full engine: no downscale, no extra compression, no watermark."""
    c = C(flask_app, "10.0.0.1").join("q@studio.test")
    me = c.req("get", "/api/me").json["user"]
    assert me["plan"] == "launch" and me["usage"]["images_limit"] == 1000 and me["usage"]["beta"] is True
    pid = c.project("wedding")
    names = ["large_24mp.jpg", "studio_16bit.tif", "graphic_alpha.png", "pet_noisy_flat.jpg"]
    for n in names:
        assert c.upload(pid, n, sample(n)).status_code == 200
    drain()
    c.req("post", f"/api/projects/{pid}/process", json={})
    drain()
    imgs = {i["filename"]: i for i in c.req("get", f"/api/projects/{pid}").json["images"]}
    for n in names:
        got = c.req("get", f"/api/images/{imgs[n]['id']}/edited").data
        ref = engine.edit_bytes(sample(n), engine.build_params("wedding"))["output"]
        assert got == ref, f"{n}: beta output differs from the full engine"
        a, b = Image.open(io.BytesIO(sample(n))), Image.open(io.BytesIO(got))
        assert a.size == b.size and a.format == b.format


def test_per_photo_style_and_project_wide_reedit(flask_app):
    c = C(flask_app, "10.0.0.2").join("s@studio.test")
    pid = c.project("wedding")
    iid = c.upload(pid, "portrait_dark_tungsten.jpg", sample("portrait_dark_tungsten.jpg")).json["image"]["id"]
    c.req("post", f"/api/projects/{pid}/process", json={})
    drain()
    wedding = c.req("get", f"/api/images/{iid}/edited").data
    c.req("post", f"/api/images/{iid}/reedit", json={"overrides": {}, "style": "cinematic"})
    drain()
    cine = c.req("get", f"/api/images/{iid}/edited").data
    assert cine != wedding
    assert cine == engine.edit_bytes(sample("portrait_dark_tungsten.jpg"), engine.build_params("cinematic"))["output"]
    # changing the project style + "re-edit whole project" drops per-photo style choices
    c.req("patch", f"/api/projects/{pid}", json={"style": "nature"})
    assert c.req("post", f"/api/projects/{pid}/process", json={"reprocess_all": True}).json["queued"] == 1
    drain()
    assert c.req("get", f"/api/images/{iid}/edited").data == engine.edit_bytes(
        sample("portrait_dark_tungsten.jpg"), engine.build_params("nature"))["output"]
    me = c.req("get", "/api/me").json["user"]
    assert me["usage"]["images_used"] == 1, "re-edits never consume the beta quota"


# ------------------------------------------------------------------ quota
def test_1000_photo_quota_for_whole_beta_and_admin_reset(flask_app):
    c = C(flask_app, "10.0.0.3").join("quota@studio.test")
    uid = c.req("get", "/api/me").json["user"]["id"]
    pid = c.project()
    db.ex("UPDATE users SET images_used=999 WHERE id=?", (uid,))
    assert c.upload(pid, "a.png", sample("graphic_alpha.png")).status_code == 200        # #1000
    r = c.upload(pid, "b.png", sample("graphic_alpha.png"))                              # #1001
    assert r.status_code == 402 and r.json["error"] == "quota_images"
    c.req("post", f"/api/projects/{pid}/process", json={})
    drain()
    u = c.req("get", "/api/me").json["user"]["usage"]
    assert u["images_used"] == 1000 and u["images_limit"] == 1000
    # the beta quota does NOT reset by itself after a month
    db.ex("UPDATE users SET period_start=? WHERE id=?", (db.now() - 40 * 86400, uid))
    assert c.req("get", "/api/me").json["user"]["usage"]["images_used"] == 1000
    assert c.upload(pid, "c.png", sample("graphic_alpha.png")).status_code == 402
    # admin resets for testing and extends the period
    a = admin(flask_app)
    assert C(flask_app, "1.1.1.1").req("post", f"/api/admin/users/{uid}/reset-quota").status_code == 401
    assert a.req("post", f"/api/admin/users/{uid}/reset-quota").status_code == 200
    assert c.req("get", "/api/me").json["user"]["usage"]["images_used"] == 0
    assert c.upload(pid, "d.png", sample("graphic_alpha.png")).status_code == 200
    before = c.req("get", "/api/me").json["user"]["trial_ends_at"]
    a.req("post", f"/api/admin/users/{uid}/extend", json={"days": 14})
    assert abs(c.req("get", "/api/me").json["user"]["trial_ends_at"] - before - 14 * 86400) < 2
    actions = {x["action"] for x in a.req("get", "/api/admin/overview").json["audit"]}
    assert {"reset_quota", "extend"} <= actions


# ------------------------------------------------------------------ reports & privacy
def test_edit_reports_respect_privacy(flask_app):
    owner = C(flask_app, "10.0.0.4").join("owner@studio.test")
    other = C(flask_app, "10.0.0.5").join("other@studio.test")
    pid = owner.project()
    ids = [owner.upload(pid, n, sample(n)).json["image"]["id"] for n in ("pet_noisy_flat.jpg", "product_bright_cool.jpg")]
    owner.req("post", f"/api/projects/{pid}/process", json={})
    drain()
    assert other.req("post", f"/api/images/{ids[0]}/report", json={"reasons": ["skin"]}).status_code == 404
    assert owner.req("post", f"/api/images/{ids[0]}/report", json={}).status_code == 400
    assert owner.req("post", f"/api/images/{ids[0]}/report",
                     json={"reasons": ["skin", "bogus"], "comment": "העור יצא כתום"}).status_code == 200
    assert owner.req("post", f"/api/images/{ids[1]}/report",
                     json={"reasons": ["white_balance"], "share_image": True}).status_code == 200
    a = admin(flask_app)
    reps = {r["filename"]: r for r in a.req("get", "/api/admin/overview").json["reports"]}
    private, shared = reps["pet_noisy_flat.jpg"], reps["product_bright_cool.jpg"]
    assert private["reasons"] == ["skin"] and private["numbers"]["exposure_ev"] is not None
    # not shared -> admin cannot see the photo, only numbers
    assert a.req("get", f"/api/admin/reports/{private['id']}/after").status_code == 403
    r = a.req("get", f"/api/admin/reports/{shared['id']}/after")
    assert r.status_code == 200 and r.mimetype == "image/jpeg"
    assert other.req("get", f"/api/admin/reports/{shared['id']}/after").status_code == 403
    # owner deletes the photo -> even a shared report no longer exposes it
    owner.req("delete", f"/api/images/{ids[1]}")
    assert a.req("get", f"/api/admin/reports/{shared['id']}/after").status_code == 404
    assert a.req("post", f"/api/admin/reports/{private['id']}/resolve").status_code == 200
    assert "view_shared_report" in {x["action"] for x in a.req("get", "/api/admin/overview").json["audit"]}


# ------------------------------------------------------------------ batch
def test_batch_of_120_photos_progress_and_full_download(flask_app):
    import zipfile
    c = C(flask_app, "10.0.0.6").join("batch@studio.test")
    pid = c.project("events")
    rng = np.random.default_rng(0)
    base = np.asarray(Image.open(os.path.join(SAMPLES, "landscape_flat_green.jpg")).convert("RGB").resize((1200, 800)))
    for k in range(120):
        im = np.clip(base.astype(np.int16) * rng.uniform(0.5, 1.3) + rng.integers(-25, 25, 3), 0, 255).astype(np.uint8)
        im = np.roll(im, k * 7, axis=1)
        b = io.BytesIO()
        Image.fromarray(im).save(b, "JPEG", quality=92)
        assert c.upload(pid, f"event/IMG_{k:04d}.jpg", b.getvalue()).status_code == 200
    drain()
    c.req("post", f"/api/projects/{pid}/process", json={})
    p = c.req("get", f"/api/projects/{pid}").json
    assert p["pending_jobs"] == 120 and p["eta_seconds"] > 0
    drain()
    p = c.req("get", f"/api/projects/{pid}").json
    assert all(i["status"] == "done" for i in p["images"]) and p["pending_jobs"] == 0 and p["eta_seconds"] == 0
    z = zipfile.ZipFile(io.BytesIO(c.req("get", f"/api/projects/{pid}/download").data))
    assert len(z.namelist()) == 120 and z.testzip() is None
    assert c.req("get", "/api/me").json["user"]["usage"]["images_used"] == 120
