"""Pydantic schemas for authentication endpoints.

These are the wire-level DTOs. They stand in front of domain entities
so the API contract can evolve independently of the database schema.
"""
from __future__ import annotations

from pydantic import BaseModel, Field, field_validator


class RequestPasswordRequest(BaseModel):
    cedula: str = Field(
        ...,
        min_length=6,
        max_length=20,
        description="Patient national ID number; digits only.",
        examples=["1020304050"],
    )

    @field_validator("cedula")
    @classmethod
    def _digits_only(cls, v: str) -> str:
        v = v.strip()
        if not v.isdigit():
            msg = "cedula must contain only digits"
            raise ValueError(msg)
        return v


class RequestPasswordResponse(BaseModel):
    message: str = Field(
        ...,
        description="Neutral message regardless of whether the cedula exists.",
    )
    expires_in_minutes: int


class LoginRequest(BaseModel):
    cedula: str = Field(..., min_length=6, max_length=20)
    temporary_password: str = Field(..., min_length=6, max_length=32)

    @field_validator("cedula")
    @classmethod
    def _digits_only(cls, v: str) -> str:
        v = v.strip()
        if not v.isdigit():
            msg = "cedula must contain only digits"
            raise ValueError(msg)
        return v


class AuthenticatedPatientPublic(BaseModel):
    id: str
    cedula: str
    full_name: str
    email: str  # masked


class LoginResponse(BaseModel):
    access_token: str
    token_type: str = "Bearer"
    expires_in: int = Field(..., description="Seconds until token expiration.")
    patient: AuthenticatedPatientPublic
