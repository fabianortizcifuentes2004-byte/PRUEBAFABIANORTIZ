"""Unit tests for the Patient domain entity."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta

from app.domain.patient import Patient


def _fresh() -> Patient:
    return Patient(
        cedula="1",
        full_name="X",
        email="x@x.com",
        password_hash=None,
        is_active=True,
        failed_login_attempts=0,
        locked_until=None,
    )


def test_is_locked_false_when_never_locked() -> None:
    assert _fresh().is_locked() is False


def test_is_locked_true_when_locked_until_in_future() -> None:
    p = _fresh()
    p.locked_until = datetime.now(UTC) + timedelta(seconds=30)
    assert p.is_locked() is True


def test_is_locked_false_after_lockout_expiry() -> None:
    p = _fresh()
    p.locked_until = datetime.now(UTC) - timedelta(seconds=30)
    assert p.is_locked() is False


def test_register_failed_attempt_locks_at_threshold() -> None:
    p = _fresh()
    p.register_failed_attempt(3, 15)
    p.register_failed_attempt(3, 15)
    assert p.locked_until is None
    p.register_failed_attempt(3, 15)
    assert p.failed_login_attempts == 3
    assert p.locked_until is not None
    assert p.locked_until > datetime.now(UTC)


def test_reset_login_attempts_clears_state() -> None:
    p = _fresh()
    p.failed_login_attempts = 7
    p.locked_until = datetime.now(UTC)
    p.reset_login_attempts()
    assert p.failed_login_attempts == 0
    assert p.locked_until is None
