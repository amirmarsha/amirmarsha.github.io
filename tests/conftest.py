"""Shared test setup: an isolated data directory for the whole test session."""
import os
import tempfile

TMP = tempfile.mkdtemp(prefix="aps_test_")
os.environ.setdefault("APS_DATA_DIR", TMP)
os.environ["APS_DB_PATH"] = os.path.join(TMP, "t.db")
os.environ["APS_STORAGE_DIR"] = os.path.join(TMP, "storage")
os.environ["APS_MASTER_KEY_FILE"] = os.path.join(TMP, "master.key")
os.environ["APS_SIGNUPS_PER_IP_DAY"] = "0"      # tests register many users from one IP; limit tested explicitly

import re  # noqa: E402
import sys  # noqa: E402
import glob  # noqa: E402
import subprocess  # noqa: E402
import pytest  # noqa: E402

_HERE = os.path.dirname(os.path.abspath(__file__))
SAMPLES = os.path.join(_HERE, "samples")  # noqa
if len(glob.glob(os.path.join(SAMPLES, "*"))) < 9:      # realistic degraded test photos, built once
    os.makedirs(SAMPLES, exist_ok=True)
    subprocess.check_call([sys.executable, os.path.join(_HERE, "make_samples.py"), SAMPLES])


def _install_seed_admin():
    """Every test database starts like a real install after first-time setup: one admin exists."""
    from server import db
    if getattr(db, "_seeded", False):
        return
    original = db.reset_for_tests

    def reset_and_seed():
        original()
        from werkzeug.security import generate_password_hash
        t = db.now()
        db.ex("""INSERT INTO users(email,email_norm,name,pw_hash,plan,lang,status,is_admin,verified_at,period_start,created_at)
                 VALUES('root@studio.test','root@studio.test','Root',?,'studio','he','active',1,?,?,?)""",
              (generate_password_hash("root-password-123"), t, t, t))
    db.reset_for_tests = reset_and_seed
    db._seeded = True


_install_seed_admin()


@pytest.fixture(scope="module", autouse=True)
def fresh_db():
    from server import db, app
    app.create_app()
    db.reset_for_tests()
    app._attempts.clear()
    yield


def verify_via_outbox(client, email):
    """Follow the verification link that was 'sent' (outbox) - exactly what the user clicks."""
    from server import db
    row = db.q1("SELECT link FROM outbox WHERE to_email=? AND link LIKE '%verify%' ORDER BY id DESC LIMIT 1", (email,))
    token = re.search(r"token=([\w\-]+)", row["link"]).group(1)
    r = client.get(f"/api/auth/verify?token={token}")
    assert r.status_code == 200, r.json
    return token
