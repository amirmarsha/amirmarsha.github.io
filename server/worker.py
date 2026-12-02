"""Processing queue workers.

Jobs live in the database, so the queue survives restarts and any number of worker
processes (on one machine or many, sharing the DB + storage) can consume it in parallel.
Run standalone with:  python -m server.worker
"""
import os
import sys
import time
import socket
import traceback
import multiprocessing as mp

from . import db, storage, config
from .plans import PLANS

sys.path.insert(0, config.BASE_DIR)
import engine  # noqa: E402

MAX_ATTEMPTS = 2


def enqueue(image_id, user_id, kind, plan="free"):
    prio = PLANS.get(plan, PLANS["launch"])["priority"] * 10 + (0 if kind == "inspect" else 1)
    existing = db.q1("SELECT id FROM jobs WHERE image_id=? AND kind=? AND status='queued'", (image_id, kind))
    if existing:
        return existing["id"]
    return db.ex("INSERT INTO jobs(image_id,user_id,kind,priority,created_at) VALUES(?,?,?,?,?)",
                 (image_id, user_id, kind, prio, db.now())).lastrowid


def claim(worker_name):
    return db.q1("""UPDATE jobs SET status='running', started_at=?, worker=?, attempts=attempts+1
                    WHERE id=(SELECT id FROM jobs WHERE status='queued' ORDER BY priority, id LIMIT 1)
                    RETURNING id, image_id, kind, attempts""", (db.now(), worker_name))


def _params_for(img, project):
    custom, ref = None, None
    if project["profile_id"]:
        prof = db.q1("SELECT * FROM style_profiles WHERE id=? AND user_id=?", (project["profile_id"], project["user_id"]))
        if prof:
            custom = db.uj(prof["params"], {})
            base = prof["base_preset"]
            if prof["reference"]:
                custom["reference"] = db.uj(prof["reference"])
                custom.setdefault("reference_strength", 0.6)
        else:
            base = project["style"]
    else:
        base = project["style"]
    ov = db.uj(img["overrides"], {})
    if ov.get("style") in engine.PRESETS:        # photographer picked another style for this photo
        base, custom = ov["style"], None
    return engine.build_params(base, custom, ov)


def _inspect(img):
    data = storage.get(storage.image_key(img["user_id"], img["project_id"], img["id"], "original"))
    res = engine.inspect_bytes(data)
    storage.put(storage.image_key(img["user_id"], img["project_id"], img["id"], "before"), res["before_preview"])
    storage.put(storage.image_key(img["user_id"], img["project_id"], img["id"], "thumb"), res["thumb"])
    a = res["analysis"]
    db.ex("""UPDATE images SET analysis=?, quality=?, hash=?, width=?, height=?, format=?,
             status=CASE WHEN status IN ('uploaded','inspecting') THEN 'ready' ELSE status END, updated_at=?
             WHERE id=?""", (db.j(a), db.j(res["quality"]), res["hash"], a["width"], a["height"], res["format"],
                             db.now(), img["id"]))
    return a, data


def _edit(img):
    project = db.q1("SELECT * FROM projects WHERE id=?", (img["project_id"],))
    if not project:
        return
    analysis = db.uj(img["analysis"])
    data = None
    if not analysis:
        analysis, data = _inspect(img)
    if data is None:
        data = storage.get(storage.image_key(img["user_id"], img["project_id"], img["id"], "original"))
    db.ex("UPDATE images SET status='processing', updated_at=? WHERE id=?", (db.now(), img["id"]))
    res = engine.edit_bytes(data, _params_for(img, project), analysis)
    k = lambda kind: storage.image_key(img["user_id"], img["project_id"], img["id"], kind)  # noqa: E731
    storage.put(k("edited"), res["output"])
    storage.put(k("after"), res["after_preview"])
    storage.put(k("thumb_after"), res["thumb"])
    db.ex("""UPDATE images SET status='done', report=?, out_size=?, error=NULL, updated_at=? WHERE id=?""",
          (db.j(res["report"]), len(res["output"]), db.now(), img["id"]))
    # Quota: an image is counted once, on its first successful edit (re-edits are free).
    if db.ex("UPDATE images SET counted=1 WHERE id=? AND counted=0", (img["id"],)).rowcount:
        db.ex("UPDATE users SET images_used=images_used+1, images_total=images_total+1 WHERE id=?", (img["user_id"],))


def run_one(worker_name) -> bool:
    job = claim(worker_name)
    if not job:
        return False
    img = db.q1("SELECT * FROM images WHERE id=?", (job["image_id"],))
    try:
        if img is not None:
            if job["kind"] == "inspect":
                if not img["analysis"]:
                    _inspect(img)
            else:
                _edit(img)
        db.ex("UPDATE jobs SET status='done', finished_at=? WHERE id=?", (db.now(), job["id"]))
    except Exception as e:  # noqa: BLE001
        traceback.print_exc()
        final = job["attempts"] >= MAX_ATTEMPTS
        db.ex("UPDATE jobs SET status=?, finished_at=? WHERE id=?", ("failed" if final else "queued", db.now(), job["id"]))
        if final and img is not None:
            db.ex("UPDATE images SET status='failed', error=?, updated_at=? WHERE id=?",
                  (f"{type(e).__name__}: {e}"[:300], db.now(), img["id"]))
    return True


def cleanup_expired():
    """Retention policy: projects past their plan's retention window are permanently deleted."""
    for p in db.q("SELECT id, user_id FROM projects WHERE expires_at < ?", (db.now(),)):
        storage.delete_prefix(f"u{p['user_id']}/p{p['id']}")
        db.ex("DELETE FROM jobs WHERE image_id IN (SELECT id FROM images WHERE project_id=?)", (p["id"],))
        db.ex("DELETE FROM projects WHERE id=?", (p["id"],))
    db.ex("DELETE FROM sessions WHERE expires < ?", (db.now(),))
    from .launch import release_expired
    release_expired()                     # unverified sign-ups past their hold give their seat back
    from .mailer import retry_failed
    retry_failed()


def worker_loop(index: int, stop_event=None):
    db._local.conn = None          # never share a sqlite connection across fork
    db.init()
    name = f"{socket.gethostname()}-{os.getpid()}-{index}"
    last_cleanup = 0
    while stop_event is None or not stop_event.is_set():
        try:
            if index == 0 and time.time() - last_cleanup > 120:
                cleanup_expired()
                last_cleanup = time.time()
            if not run_one(name):
                time.sleep(0.4)
        except Exception:  # noqa: BLE001
            traceback.print_exc()
            time.sleep(2)


def recover_stale():
    db.ex("UPDATE jobs SET status='queued' WHERE status='running' AND started_at < ?", (db.now() - 900,))


def start_workers(n: int):
    db.init()
    db.ex("UPDATE jobs SET status='queued' WHERE status='running'")   # crashed mid-job last run
    ctx = mp.get_context("fork")
    procs = []
    for i in range(n):
        p = ctx.Process(target=worker_loop, args=(i,), daemon=True)
        p.start()
        procs.append(p)
    return procs


if __name__ == "__main__":
    n = config.WORKERS
    print(f"starting {n} workers")
    for p in start_workers(n):
        p.join()
