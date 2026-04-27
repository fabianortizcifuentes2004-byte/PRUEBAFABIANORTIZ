"""Security primitives: password hashing, JWT issuance/validation,
one-time-password generation and HMAC-signed download URLs.

Kept in a single module so that the cryptographic policy of the app
(algorithms, lengths, rotation) has one home.
"""
from __future__ import annotations

import base64
import hmac
import json
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from hashlib import sha256

from jose import JWTError, jwt
from passlib.context import CryptContext

# bcrypt via passlib. cost=10 is a reasonable default for a portal that
# hashes an OTP at request time — higher costs make the request latency
# dominated by the hash.
_pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")

# Unambiguous alphabet: excludes 0/O, 1/I/l so patients don't mistype.
_OTP_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"


# ── Password / OTP hashing ─────────────────────────────────────────

def hash_secret(plain: str) -> str:
    """bcrypt-hash a password or OTP for storage."""
    return _pwd_context.hash(plain)


def verify_secret(plain: str, hashed: str) -> bool:
    """Constant-time verification of a plaintext against a bcrypt hash."""
    try:
        return _pwd_context.verify(plain, hashed)
    except ValueError:
        # Malformed hash: treat as mismatch rather than crashing.
        return False


# ── OTP generation ────────────────────────────────────────────────

def generate_otp(length: int = 8) -> str:
    """Generate a cryptographically-random OTP from the unambiguous alphabet."""
    if not 6 <= length <= 32:
        msg = "OTP length must be between 6 and 32."
        raise ValueError(msg)
    return "".join(secrets.choice(_OTP_ALPHABET) for _ in range(length))


# ── JWT ───────────────────────────────────────────────────────────

def create_access_token(
    subject: str,
    secret: str,
    *,
    extra_claims: dict[str, object] | None = None,
    expires_minutes: int = 60,
    algorithm: str = "HS256",
    issuer: str = "clinical-docs",
    audience: str = "clinical-docs-api",
) -> tuple[str, int]:
    """Sign and return (token, expires_in_seconds)."""
    now = datetime.now(UTC)
    expire = now + timedelta(minutes=expires_minutes)
    payload: dict[str, object] = {
        "sub": subject,
        "iat": int(now.timestamp()),
        "exp": int(expire.timestamp()),
        "iss": issuer,
        "aud": audience,
    }
    if extra_claims:
        payload.update(extra_claims)
    token = jwt.encode(payload, secret, algorithm=algorithm)
    return token, expires_minutes * 60


def decode_access_token(
    token: str,
    secret: str,
    *,
    algorithm: str = "HS256",
    audience: str = "clinical-docs-api",
) -> dict[str, object]:
    """Decode + verify a JWT. Raises JWTError on any failure."""
    return jwt.decode(token, secret, algorithms=[algorithm], audience=audience)


# Re-export for callers that want to catch validation errors explicitly.
__all_errors__ = (JWTError,)


# ── HMAC-signed download URLs ─────────────────────────────────────
#
# The signed-URL token is self-contained and carries:
#   - the storage key (opaque object id)
#   - an expiration timestamp
#   - a random nonce
#   - the filename to serve
#
# Signing with HMAC-SHA256 prevents tampering; constant-time compare on
# verify prevents timing side-channels.


@dataclass(frozen=True)
class SignedPayload:
    key: str
    exp: int  # unix epoch seconds
    filename: str
    nonce: str


def sign_payload(payload: SignedPayload, secret: str) -> str:
    raw = json.dumps(
        {
            "key": payload.key,
            "exp": payload.exp,
            "fn": payload.filename,
            "n": payload.nonce,
        },
        separators=(",", ":"),
        sort_keys=True,
    ).encode("utf-8")
    body = base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")
    mac = hmac.new(secret.encode("utf-8"), body.encode("ascii"), sha256).digest()
    sig = base64.urlsafe_b64encode(mac).decode("ascii").rstrip("=")
    return f"{body}.{sig}"


def verify_signed_token(token: str, secret: str) -> SignedPayload | None:
    """Return the decoded payload if the token is valid and unexpired, else None."""
    try:
        body, sig = token.split(".", 1)
    except ValueError:
        return None

    expected = hmac.new(secret.encode("utf-8"), body.encode("ascii"), sha256).digest()
    expected_sig = base64.urlsafe_b64encode(expected).decode("ascii").rstrip("=")
    if not hmac.compare_digest(sig, expected_sig):
        return None

    try:
        padded = body + "=" * (-len(body) % 4)
        data = json.loads(base64.urlsafe_b64decode(padded.encode("ascii")))
    except (ValueError, json.JSONDecodeError):
        return None

    if not isinstance(data, dict) or "exp" not in data:
        return None

    if int(data["exp"]) < int(datetime.now(UTC).timestamp()):
        return None

    return SignedPayload(
        key=str(data.get("key", "")),
        exp=int(data["exp"]),
        filename=str(data.get("fn", "document.pdf")),
        nonce=str(data.get("n", "")),
    )


def build_signed_token(
    key: str,
    filename: str,
    secret: str,
    expires_in_seconds: int,
) -> tuple[str, datetime]:
    exp_dt = datetime.now(UTC) + timedelta(seconds=expires_in_seconds)
    payload = SignedPayload(
        key=key,
        exp=int(exp_dt.timestamp()),
        filename=filename,
        nonce=secrets.token_hex(8),
    )
    return sign_payload(payload, secret), exp_dt


def mask_email(email: str) -> str:
    """Partially hide an email address for display in auth responses."""
    if "@" not in email:
        return email
    local, domain = email.split("@", 1)
    visible = local[: min(2, len(local))]
    return f"{visible}{'*' * max(1, len(local) - len(visible))}@{domain}"
