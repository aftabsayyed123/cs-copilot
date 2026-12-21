from datetime import datetime, timedelta, timezone

import jwt
import pytest

from app.security import create_token, decode_token, has_role, hash_password, verify_password

SECRET = "s" * 40


def test_password_hash_and_verify():
    stored = hash_password("correct horse")
    assert stored.startswith("pbkdf2$")
    assert verify_password("correct horse", stored)
    assert not verify_password("wrong", stored)
    assert hash_password("same") != hash_password("same")      # random salt
    assert not verify_password("x", "garbage")


def test_token_round_trip():
    claims = decode_token(SECRET, create_token(SECRET, "a@acme.test", "acme", "agent", 5))
    assert claims["tenant"] == "acme" and claims["role"] == "agent"


def test_expired_and_tampered_tokens_fail():
    expired = jwt.encode({"sub": "a", "tenant": "acme", "role": "admin",
                          "exp": datetime.now(timezone.utc) - timedelta(minutes=1)}, SECRET, algorithm="HS256")
    with pytest.raises(jwt.PyJWTError):
        decode_token(SECRET, expired)
    with pytest.raises(jwt.PyJWTError):
        decode_token(SECRET, create_token("other-secret-" * 3, "a", "acme", "admin", 5))
    none_alg = jwt.encode({"sub": "a", "tenant": "acme", "role": "admin",
                           "exp": datetime.now(timezone.utc) + timedelta(minutes=5)}, key=None, algorithm="none")
    with pytest.raises(jwt.PyJWTError):
        decode_token(SECRET, none_alg)


def test_role_ranking():
    assert has_role("admin", "supervisor")
    assert has_role("supervisor", "agent")
    assert not has_role("agent", "supervisor")
    assert not has_role("hacker", "agent")
