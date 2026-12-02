"""Encrypted object storage.

Every object is encrypted at rest with AES-256-GCM (authenticated encryption) using a
per-object random nonce; the object key is bound as associated data so files cannot be
swapped between users. Local disk backend; the same get/put/delete interface can be
backed by S3/R2/GCS in production.
"""
import os
import secrets
import shutil
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from . import config

_aes = None


def _key() -> bytes:
    if config.MASTER_KEY_HEX:
        return bytes.fromhex(config.MASTER_KEY_HEX)
    os.makedirs(os.path.dirname(config.MASTER_KEY_FILE), exist_ok=True)
    if not os.path.exists(config.MASTER_KEY_FILE):
        fd = os.open(config.MASTER_KEY_FILE, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(secrets.token_hex(32))
    with open(config.MASTER_KEY_FILE) as f:
        return bytes.fromhex(f.read().strip())


def _cipher():
    global _aes
    if _aes is None:
        _aes = AESGCM(_key())
    return _aes


def _path(key: str) -> str:
    if ".." in key or key.startswith("/"):
        raise ValueError("bad key")
    return os.path.join(config.STORAGE_DIR, key)


def image_key(user_id, project_id, image_id, kind):
    return f"u{user_id}/p{project_id}/i{image_id}/{kind}"


def put(key: str, data: bytes):
    p = _path(key)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    nonce = secrets.token_bytes(12)
    blob = nonce + _cipher().encrypt(nonce, data, key.encode())
    tmp = p + ".tmp"
    with open(tmp, "wb") as f:
        f.write(blob)
    os.replace(tmp, p)


def get(key: str) -> bytes:
    with open(_path(key), "rb") as f:
        blob = f.read()
    return _cipher().decrypt(blob[:12], blob[12:], key.encode())


def exists(key: str) -> bool:
    return os.path.exists(_path(key))


def delete_prefix(prefix: str):
    p = _path(prefix)
    if os.path.isdir(p):
        shutil.rmtree(p, ignore_errors=True)
    elif os.path.exists(p):
        os.remove(p)
