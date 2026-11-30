"""
Local account store for Clipsum.

Accounts live in data/users.json (gitignored). Passwords are never stored in
plain text: each entry keeps a PBKDF2-SHA256 hash with a per-account salt.

The .env credentials (LOGIN_USERNAME / LOGIN_PASSWORD) are seeded as the first
account the very first time the app runs, so you are never locked out.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import threading
import time
from pathlib import Path
from typing import Optional

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
USERS_FILE = DATA_DIR / "users.json"

USERNAME_PATTERN = re.compile(r"^[A-Za-z0-9._-]{3,32}$")
MIN_PASSWORD_LENGTH = 6
PBKDF2_ITERATIONS = 240_000

_lock = threading.Lock()


class AccountError(Exception):
    """Raised when an account cannot be created."""

    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.status_code = status_code


def _hash_password(password: str, salt: Optional[bytes] = None) -> str:
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, PBKDF2_ITERATIONS)
    return "pbkdf2_sha256${}${}${}".format(
        PBKDF2_ITERATIONS,
        base64.b64encode(salt).decode(),
        base64.b64encode(digest).decode(),
    )


def _verify_password(password: str, stored: str) -> bool:
    try:
        algorithm, iterations, salt_b64, digest_b64 = stored.split("$", 3)
        if algorithm != "pbkdf2_sha256":
            return False
        salt = base64.b64decode(salt_b64)
        expected = base64.b64decode(digest_b64)
        actual = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, int(iterations))
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(actual, expected)


def _read() -> dict:
    if not USERS_FILE.exists():
        return {}
    try:
        raw = json.loads(USERS_FILE.read_text(encoding="utf-8") or "{}")
    except (OSError, ValueError):
        return {}
    users = raw.get("users") if isinstance(raw, dict) else None
    return users if isinstance(users, dict) else {}


def _write(users: dict) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    temp = USERS_FILE.with_suffix(".json.tmp")
    temp.write_text(json.dumps({"users": users}, indent=2), encoding="utf-8")
    os.replace(temp, USERS_FILE)


def normalise_username(username: str) -> str:
    return username.strip().lower()


def validate_signup(username: str, password: str) -> str:
    """Return a human-readable problem with the details, or an empty string."""
    if not USERNAME_PATTERN.match(username.strip()):
        return "Use 3–32 characters: letters, numbers, dots, dashes or underscores."
    if len(password) < MIN_PASSWORD_LENGTH:
        return f"Use a password with at least {MIN_PASSWORD_LENGTH} characters."
    if password.strip() != password:
        return "The password cannot start or end with a space."
    return ""


def create_user(username: str, password: str) -> str:
    """Create an account and return its stored (normalised) username."""
    problem = validate_signup(username, password)
    if problem:
        raise AccountError(problem)

    key = normalise_username(username)
    if not key:
        raise AccountError("Choose a username.")

    with _lock:
        users = _read()
        if key in users:
            raise AccountError(
                "That username is already taken. Try signing in instead.",
                status_code=409,
            )
        users[key] = {
            "password": _hash_password(password),
            "created_at": int(time.time()),
        }
        _write(users)
    return key


def authenticate(username: str, password: str) -> Optional[str]:
    """Return the account name when the credentials match, otherwise None."""
    key = normalise_username(username)
    if not key or not password:
        return None

    with _lock:
        users = _read()

    record = users.get(key)
    if record is None:
        # Spend similar time on unknown users so timing does not reveal which
        # usernames exist.
        _hash_password(password)
        return None
    if not _verify_password(password, str(record.get("password", ""))):
        return None
    return key


def user_exists(username: str) -> bool:
    with _lock:
        return normalise_username(username) in _read()


def seed_default_account(username: str, password: str) -> None:
    """Create the .env account the first time, so a fresh install can sign in."""
    if not username or not password:
        return
    with _lock:
        users = _read()
        if users:
            return
        key = normalise_username(username)
        users[key] = {
            "password": _hash_password(password),
            "created_at": int(time.time()),
        }
        _write(users)
