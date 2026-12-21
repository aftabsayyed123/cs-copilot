"""Passwords, JWT tokens and roles."""
import hashlib
import hmac
import os
from datetime import datetime, timedelta, timezone

import jwt

ROLES = ("agent", "supervisor", "admin")
RANK = {role: index for index, role in enumerate(ROLES)}
ITERATIONS = 200_000


def hash_password(password: str) -> str:
    salt = os.urandom(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, ITERATIONS)
    return f"pbkdf2${ITERATIONS}${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        _, iterations, salt_hex, digest_hex = stored.split("$")
    except ValueError:
        return False
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt_hex), int(iterations))
    return hmac.compare_digest(digest.hex(), digest_hex)       # constant time: no timing leaks


def create_token(secret: str, email: str, tenant_id: str, role: str, minutes: int) -> str:
    now = datetime.now(timezone.utc)
    claims = {"sub": email, "tenant": tenant_id, "role": role, "iat": now, "exp": now + timedelta(minutes=minutes)}
    return jwt.encode(claims, secret, algorithm="HS256")


def decode_token(secret: str, token: str) -> dict:
    """Raises jwt.PyJWTError for a bad signature, an expired token or a missing claim."""
    return jwt.decode(token, secret, algorithms=["HS256"], options={"require": ["exp", "sub", "tenant", "role"]})


def has_role(user_role: str, needed: str) -> bool:
    return RANK.get(user_role, -1) >= RANK[needed]
