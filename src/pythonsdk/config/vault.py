"""Read-side of the gosdk `.env.vault` format (ENV-VAULT-2).

Files are written by gosdk's `config vault` command; this module only opens
them, by master password (scrypt KEK) or by device-bound token (HKDF).
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import struct
import time

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

MAGIC = "ENV-VAULT-2"
TOKEN_INFO = "gosdk-vault-token-v1"
DEVICE_KEY_ENV = "VAULT_DEVICE_KEY_FILE"
DEVICE_KEY_FILE = "vault-device.key"
_KEY_LEN = 32
_NONCE_LEN = 12
_EXP_LEN = 8
_DEK_AAD = "__dek__"


class VaultError(Exception):
    pass


class WrongPassword(VaultError):
    pass


class BadToken(VaultError):
    pass


class TokenExpired(VaultError):
    pass


class BadFormat(VaultError):
    pass


def _unseal(key: bytes, aad: str, blob: str) -> bytes:
    try:
        raw = base64.b64decode(blob)
    except ValueError as e:
        raise BadFormat("invalid base64") from e
    if len(raw) < _NONCE_LEN:
        raise BadFormat("blob too short")
    try:
        return AESGCM(key).decrypt(raw[:_NONCE_LEN], raw[_NONCE_LEN:], aad.encode())
    except Exception as e:  # InvalidTag
        raise WrongPassword("wrong password or corrupt vault") from e


def _parse(data: bytes | str) -> tuple[dict, bytes]:
    try:
        f = json.loads(data)
    except ValueError as e:
        raise BadFormat("not a vault file") from e
    if f.get("magic") != MAGIC or not f.get("dek"):
        raise BadFormat("not a vault file")
    if f.get("kdf", {}).get("name") != "scrypt":
        raise BadFormat(f"unsupported kdf {f.get('kdf')}")
    return f, base64.b64decode(f["salt"])


def _decrypt_all(f: dict, dek: bytes) -> dict[str, str]:
    return {k: _unseal(dek, k, blob).decode() for k, blob in (f.get("secrets") or {}).items()}


def open_vault(data: bytes | str, password: bytes | str) -> dict[str, str]:
    """Decrypt every secret with the master password."""
    if not password:
        raise VaultError("empty password")
    if isinstance(password, str):
        password = password.encode()
    f, salt = _parse(data)
    kdf = f["kdf"]
    kek = hashlib.scrypt(
        password, salt=salt, n=kdf["n"], r=kdf["r"], p=kdf["p"],
        dklen=_KEY_LEN, maxmem=256 * 1024 * 1024,
    )
    dek = _unseal(kek, _DEK_AAD, f["dek"])
    return _decrypt_all(f, dek)


def token_expiry(token: str) -> float:
    raw = _b64url(token)
    if len(raw) < _EXP_LEN:
        raise BadToken("bad token")
    return float(struct.unpack(">Q", raw[:_EXP_LEN])[0])


def open_with_token(data: bytes | str, device_key: bytes, token: str) -> dict[str, str]:
    """Decrypt every secret with a token issued for this device key."""
    if not device_key or len(device_key) != _KEY_LEN:
        raise BadToken("no device key")
    f, _ = _parse(data)
    raw = _b64url(token)
    if len(raw) < _EXP_LEN + _NONCE_LEN + 1:
        raise BadToken("bad token")
    exp_bytes = raw[:_EXP_LEN]
    exp = struct.unpack(">Q", exp_bytes)[0]
    if time.time() > exp:
        raise TokenExpired(f"token expired at {exp}")
    token_key = HKDF(
        algorithm=hashes.SHA256(), length=_KEY_LEN, salt=None,
        info=f"{TOKEN_INFO}|{exp}".encode(),
    ).derive(device_key)
    body = raw[_EXP_LEN:]
    try:
        dek = AESGCM(token_key).decrypt(body[:_NONCE_LEN], body[_NONCE_LEN:], exp_bytes)
    except Exception as e:
        raise BadToken("token does not match device key") from e
    try:
        return _decrypt_all(f, dek)
    except WrongPassword as e:
        raise BadToken("token does not match vault") from e


def default_device_key_path() -> str:
    p = os.environ.get(DEVICE_KEY_ENV, "").strip()
    if p:
        return p
    base = os.environ.get("XDG_CONFIG_HOME", "").strip() or os.path.join(os.path.expanduser("~"), ".config")
    return os.path.join(base, "gosdk", DEVICE_KEY_FILE)


def load_device_key(path: str | None = None) -> bytes:
    path = path or default_device_key_path()
    try:
        with open(path, "rb") as fh:
            key = fh.read()
    except FileNotFoundError as e:
        raise BadToken(f"no device key: {path}") from e
    if len(key) != _KEY_LEN:
        raise BadToken(f"device key length {len(key)}, want {_KEY_LEN}")
    return key


def _b64url(token: str) -> bytes:
    t = token.strip()
    try:
        return base64.urlsafe_b64decode(t + "=" * (-len(t) % 4))
    except ValueError as e:
        raise BadToken("bad token") from e
