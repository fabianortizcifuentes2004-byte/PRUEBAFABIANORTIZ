"""Unit tests for app.core.security."""
from __future__ import annotations

import pytest

from app.core.security import (
    build_signed_token,
    create_access_token,
    decode_access_token,
    generate_otp,
    hash_secret,
    mask_email,
    verify_secret,
    verify_signed_token,
)

SECRET = "x" * 40


# ── OTP ───────────────────────────────────────────────────────────

def test_otp_has_requested_length() -> None:
    assert len(generate_otp(8)) == 8
    assert len(generate_otp(12)) == 12


def test_otp_uses_only_unambiguous_alphabet() -> None:
    code = generate_otp(32)
    allowed = set("ABCDEFGHJKMNPQRSTUVWXYZ23456789")
    assert set(code).issubset(allowed)


def test_otp_rejects_out_of_range_lengths() -> None:
    with pytest.raises(ValueError):
        generate_otp(3)
    with pytest.raises(ValueError):
        generate_otp(100)


def test_otp_samples_are_practically_unique() -> None:
    # 300 draws from a 31^10 space; collisions are vanishingly unlikely.
    samples = {generate_otp(10) for _ in range(300)}
    assert len(samples) == 300


# ── bcrypt hashing ────────────────────────────────────────────────

def test_hash_and_verify_roundtrip() -> None:
    h = hash_secret("A9F3B7X2")
    assert verify_secret("A9F3B7X2", h) is True
    assert verify_secret("WRONG", h) is False


def test_verify_returns_false_for_malformed_hash() -> None:
    assert verify_secret("whatever", "not-a-bcrypt-hash") is False


# ── JWT ───────────────────────────────────────────────────────────

def test_jwt_roundtrip_preserves_subject_and_claims() -> None:
    token, expires_in = create_access_token(
        subject="abc-123",
        secret=SECRET,
        extra_claims={"cedula": "1020304050"},
        expires_minutes=60,
    )
    assert expires_in == 3600
    payload = decode_access_token(token, SECRET)
    assert payload["sub"] == "abc-123"
    assert payload["cedula"] == "1020304050"


def test_jwt_with_wrong_secret_is_rejected() -> None:
    from jose import JWTError

    token, _ = create_access_token("abc", SECRET, expires_minutes=5)
    with pytest.raises(JWTError):
        decode_access_token(token, "y" * 40)


# ── Signed URLs ──────────────────────────────────────────────────

def test_signed_token_roundtrip() -> None:
    token, _exp = build_signed_token(
        key="patient-1/file.pdf",
        filename="file.pdf",
        secret=SECRET,
        expires_in_seconds=60,
    )
    payload = verify_signed_token(token, SECRET)
    assert payload is not None
    assert payload.key == "patient-1/file.pdf"
    assert payload.filename == "file.pdf"


def test_signed_token_fails_with_wrong_secret() -> None:
    token, _ = build_signed_token("k", "f.pdf", SECRET, 60)
    assert verify_signed_token(token, "y" * 40) is None


def test_signed_token_is_rejected_after_expiry() -> None:
    # Use a negative expiry to avoid relying on real-time sleep in tests.
    token, _ = build_signed_token("k", "f.pdf", SECRET, expires_in_seconds=-1)
    assert verify_signed_token(token, SECRET) is None


def test_signed_token_rejects_tampering() -> None:
    token, _ = build_signed_token("k", "f.pdf", SECRET, 60)
    body, sig = token.split(".", 1)
    # Flip a bit in the payload; signature must no longer match.
    tampered = body[:-1] + ("A" if body[-1] != "A" else "B") + "." + sig
    assert verify_signed_token(tampered, SECRET) is None


# ── Email masking ────────────────────────────────────────────────

def test_mask_email_keeps_first_two_chars() -> None:
    assert mask_email("maria@example.com").startswith("ma")
    assert "@example.com" in mask_email("maria@example.com")
    assert "*" in mask_email("maria@example.com")


def test_mask_email_passthrough_for_malformed() -> None:
    assert mask_email("not-an-email") == "not-an-email"
