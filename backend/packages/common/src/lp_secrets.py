"""Encrypt / decrypt LP connection passwords (Fernet, key LP_SECRETS_KEY).

The key lives only in the server's .env. Without it nothing can be stored or
read: the admin panel refuses to save a password and the hub keeps its
current connection.
"""
from __future__ import annotations

from functools import lru_cache


class LPSecretsUnavailable(RuntimeError):
    pass


@lru_cache(maxsize=1)
def _fernet():
    from cryptography.fernet import Fernet
    from .config import get_settings
    key = (get_settings().LP_SECRETS_KEY or "").strip()
    if not key:
        raise LPSecretsUnavailable("LP_SECRETS_KEY is not set on the server")
    try:
        return Fernet(key.encode())
    except Exception as exc:  # malformed key
        raise LPSecretsUnavailable(f"LP_SECRETS_KEY is not a valid Fernet key: {exc}") from exc


def encrypt_secret(plain: str) -> str:
    if not plain:
        return ""
    return _fernet().encrypt(plain.encode()).decode()


def decrypt_secret(token: str) -> str:
    if not token:
        return ""
    return _fernet().decrypt(token.encode()).decode()
