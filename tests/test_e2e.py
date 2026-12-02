"""End-to-end tests: real uploads, real processing, real file checks.

    python -m pytest -q tests
"""
import io
import os
import glob
import zipfile
import tempfile

import numpy as np
import pytest
from PIL import Image

from server import app as appmod, worker, db, config  # noqa: E402
from conftest import verify_via_outbox  # noqa: E402

SAMPLES = os.path.join(os.path.dirname(__file__), "samples")
if len(glob.glob(os.path.join(SAMPLES, "*"))) < 9:   # build the realistic degraded test photos once
    import subprocess, sys
    os.makedirs(SAMPLES, exist_ok=True)
    subprocess.check_call([sys.executable, os.path.join(os.path.dirname(__file__), "make_samples.py"), SAMPLES])


def drain():
    while worker.run_one("test"):
        pass


class Client:
    def __init__(self, c):
        self.c, self.csrf = c, None

    def req(self, method, url, **kw):
        h = kw.pop("headers", {})
        if self.csrf:
            h["X-CSRF-Token"] = self.csrf
        return getattr(self.c, method)(url, headers=h, **kw)

    def register(self, email, pw="password123", name="Tester"):
        r = self.req("post", "/api/auth/register", json={"email": email, "password": pw, "name": name})
        assert r.status_code == 200, r.json
        self.csrf = r.json["csrf"]
        verify_via_outbox(self.c, email)
        return self.req("get", "/api/me").json["user"]


@pytest.fixture(scope="module")
def flask_app():
    a = appmod.create_app()
    a.testing = True
    return a


@pytest.fixture()
def client(flask_app):
    return Client(flask_app.test_client())


def upload_all(cl, pid, files):
    out = []
    for f in files:
        with open(f, "rb") as fh:
            r = cl.req("post", f"/api/projects/{pid}/images",
                       data={"file": (io.BytesIO(fh.read()), os.path.basename(f))}, content_type="multipart/form-data")
        assert r.status_code == 200, r.json
        out.append(r.json["image"])
    return out


def test_full_workflow(client):
    cl = client
    cl.register("a@studio.test")
    pid = cl.req("post", "/api/projects", json={"name": "חתונה – נועה ואיתי", "style": "wedding"}).json["project"]["id"]
    files = sorted(glob.glob(SAMPLES + "/*"))
    imgs = upload_all(cl, pid, files)
    drain()  # inspection jobs
    proj = cl.req("get", f"/api/projects/{pid}").json
    assert all(i["status"] == "ready" for i in proj["images"]), [i["status"] for i in proj["images"]]

    # culling: blurry and duplicate detection
    byname = {i["filename"]: i for i in cl.req("post", f"/api/projects/{pid}/cull").json["images"]}
    assert "blurry" in byname["portrait_blurry.jpg"]["flags"]
    assert "blurry" not in byname["product_bright_cool.jpg"]["flags"]
    assert byname["portrait_dark_tungsten_2.jpg"]["duplicate_of"] or byname["portrait_dark_tungsten.jpg"]["duplicate_of"]
    assert "noisy" in byname["pet_noisy_flat.jpg"]["flags"]

    r = cl.req("post", f"/api/projects/{pid}/process", json={})
    assert r.json["queued"] == len(files)
    drain()
    proj = cl.req("get", f"/api/projects/{pid}").json
    assert all(i["status"] == "done" for i in proj["images"]), [(i["filename"], i["error"]) for i in proj["images"]]
    assert proj["pending_jobs"] == 0

    # every edited file: valid, same dimensions, same format, metadata kept, pixels changed
    for i in proj["images"]:
        src = open(os.path.join(SAMPLES, i["filename"]), "rb").read()
        r = cl.req("get", f"/api/images/{i['id']}/edited")
        assert r.status_code == 200
        r.headers["Content-Disposition"].encode("latin-1")
        out = r.data
        a, b = Image.open(io.BytesIO(src)), Image.open(io.BytesIO(out))
        assert a.size == b.size, i["filename"]
        assert a.format == b.format, i["filename"]
        b.load()
        if a.format == "JPEG":
            # quality 95, no chroma subsampling: luma quantisation table must be very fine
            assert np.mean(list(b.quantization[0])) < 7  # q95 ~5.8, q90 ~11.5, "JPEG re-encoded at too low quality"
            assert b.info.get("exif") or not a.info.get("exif"), "EXIF must be kept"
        if i["filename"].endswith(".png"):
            assert b.mode == "RGBA" and np.asarray(b)[0, 0, 3] == 0 and np.asarray(b)[200, 200, 3] == 255
        if i["filename"].endswith(".tif"):
            import cv2
            arr = cv2.imdecode(np.frombuffer(out, np.uint8), cv2.IMREAD_UNCHANGED)
            assert arr.dtype == np.uint16, "16-bit depth must be preserved"
        diff = np.abs(np.asarray(a.convert("RGB"), np.int16) - np.asarray(b.convert("RGB"), np.int16)).mean()
        assert diff > 1.0, f"{i['filename']} was not edited"
        assert i["report"]["exposure_ev"] is not None
        for kind in ("before", "after", "thumb", "thumb_after"):
            assert cl.req("get", f"/api/images/{i['id']}/{kind}").status_code == 200

    # dark tungsten portrait must come out brighter and less orange
    i = byname["portrait_dark_tungsten.jpg"]
    a = np.asarray(Image.open(os.path.join(SAMPLES, i["filename"])).convert("RGB"), np.float32)
    b = np.asarray(Image.open(io.BytesIO(cl.req("get", f"/api/images/{i['id']}/edited").data)).convert("RGB"), np.float32)
    assert b.mean() > a.mean() + 8
    assert (b[..., 0].mean() / b[..., 2].mean()) < (a[..., 0].mean() / a[..., 2].mean())

    # re-edit one image with manual overrides
    iid = proj["images"][0]["id"]
    before_bytes = cl.req("get", f"/api/images/{iid}/edited").data
    cl.req("post", f"/api/images/{iid}/reedit", json={"overrides": {"exposure_bias": 0.7, "temperature": 30}})
    drain()
    after_bytes = cl.req("get", f"/api/images/{iid}/edited").data
    assert after_bytes != before_bytes
    x = np.asarray(Image.open(io.BytesIO(before_bytes)).convert("RGB"), np.float32).mean()
    y = np.asarray(Image.open(io.BytesIO(after_bytes)).convert("RGB"), np.float32).mean()
    assert y > x
    me = cl.req("get", "/api/me").json["user"]
    assert me["usage"]["images_used"] == len(files), "re-edits must not consume quota twice"

    # ZIP download contains every edited photo
    r = cl.req("get", f"/api/projects/{pid}/download")
    for k, v in r.headers.items():
        v.encode("latin-1")            # real WSGI servers reject non-latin-1 headers (Hebrew names!)
    assert "filename*=UTF-8''" in r.headers["Content-Disposition"]
    z = zipfile.ZipFile(io.BytesIO(r.data))
    assert sorted(z.namelist()) == sorted(os.path.basename(f) for f in files)
    assert z.testzip() is None

    # encryption at rest: stored originals are not readable image files
    raw = open(glob.glob(os.path.join(config.STORAGE_DIR, "u*/p*/i*/original"))[0], "rb").read()
    assert not raw.startswith(b"\xff\xd8") and b"JFIF" not in raw[:64] and b"PNG" not in raw[:16]

    # delete project removes files
    cl.req("delete", f"/api/projects/{pid}")
    assert not glob.glob(os.path.join(config.STORAGE_DIR, f"u{me['id']}/p{pid}"))


def test_isolation_and_security(flask_app):
    a, b = Client(flask_app.test_client()), Client(flask_app.test_client())
    a.register("owner@studio.test")
    b.register("intruder@studio.test")
    pid = a.req("post", "/api/projects", json={"name": "Private"}).json["project"]["id"]
    img = upload_all(a, pid, [os.path.join(SAMPLES, "graphic_alpha.png")])[0]
    drain()
    assert b.req("get", f"/api/projects/{pid}").status_code == 404
    assert b.req("get", f"/api/images/{img['id']}/original").status_code == 404
    assert b.req("delete", f"/api/projects/{pid}").status_code == 404
    assert b.req("post", f"/api/images/{img['id']}/reedit", json={}).status_code == 404
    assert len(b.req("get", "/api/projects").json["projects"]) == 0
    # CSRF required for state-changing calls
    a.csrf, saved = None, a.csrf
    assert a.req("post", "/api/projects", json={"name": "x"}).status_code == 403
    a.csrf = saved
    # unauthenticated
    anon = Client(flask_app.test_client())
    assert anon.req("get", "/api/projects").status_code == 401
    # fake image is rejected
    r = a.req("post", f"/api/projects/{pid}/images", data={"file": (io.BytesIO(b"<?php evil ?>"), "x.jpg")},
              content_type="multipart/form-data")
    assert r.status_code == 400
    # wrong password
    assert anon.req("post", "/api/auth/login", json={"email": "owner@studio.test", "password": "nope12345"}).status_code == 401
    # training consent is off by default
    assert a.req("get", "/api/me").json["user"]["training_consent"] is False


def test_launch_plan_quota_and_styles(flask_app):
    c = Client(flask_app.test_client())
    u = c.register("plan@studio.test")
    assert u["plan"] == "launch" and u["state"] == "active"
    assert u["limits"]["reference_styles"] is True        # founding members get every capability
    pid = c.req("post", "/api/projects", json={"name": "Q"}).json["project"]["id"]
    # reference-learned personal style works on the launch plan
    with open(os.path.join(SAMPLES, "product_bright_cool.jpg"), "rb") as fh:
        ref = fh.read()
    r = c.req("post", "/api/profiles", data={"data": '{"name":"My look","base_preset":"wedding","params":{"temperature":12}}',
                                             "reference": (io.BytesIO(ref), "ref.jpg")}, content_type="multipart/form-data")
    assert r.status_code == 200 and r.json["profile"]["has_reference"]
    c.req("patch", f"/api/projects/{pid}", json={"profile_id": r.json["profile"]["id"]})
    upload_all(c, pid, [os.path.join(SAMPLES, "portrait_dark_tungsten.jpg")])
    c.req("post", f"/api/projects/{pid}/process", json={})
    drain()
    assert c.req("get", f"/api/projects/{pid}").json["images"][0]["status"] == "done"
    # anti-abuse monthly guard still applies
    db.ex("UPDATE users SET images_used=5000 WHERE id=?", (u["id"],))
    r = c.req("post", f"/api/projects/{pid}/images",
              data={"file": (open(os.path.join(SAMPLES, "graphic_alpha.png"), "rb"), "a.png")},
              content_type="multipart/form-data")
    assert r.status_code == 402 and r.json["error"] == "quota_images"
    # paid plans exist in code but are switched off: no plan change, nothing offered
    assert c.req("post", "/api/billing/change-plan", json={"plan": "pro"}).status_code == 403
    plans = c.req("get", "/api/plans").json
    assert [p["key"] for p in plans["plans"]] == ["launch"] and plans["paid_plans_enabled"] is False
