"""Authentication endpoints."""
from __future__ import annotations

from fastapi import APIRouter, Request, status

from app.api.deps import AuthServiceDep
from app.schemas.auth import (
    LoginRequest,
    LoginResponse,
    RequestPasswordRequest,
    RequestPasswordResponse,
)

router = APIRouter(prefix="/auth", tags=["Authentication"])


@router.post(
    "/request-password",
    response_model=RequestPasswordResponse,
    status_code=status.HTTP_200_OK,
    summary="Request a one-time temporary password",
    description=(
        "Issues a short-lived one-time password and emails it to the "
        "registered address. The response is deliberately neutral: it "
        "returns the same success message whether or not the cedula is "
        "registered, to prevent user-enumeration attacks."
    ),
    responses={
        400: {"description": "Validation error"},
        429: {"description": "Too many requests"},
    },
)
async def request_password(
    payload: RequestPasswordRequest,
    request: Request,
    auth_service: AuthServiceDep,
) -> RequestPasswordResponse:
    client_ip = request.client.host if request.client else None
    return await auth_service.request_password(payload.cedula, client_ip)


@router.post(
    "/login",
    response_model=LoginResponse,
    status_code=status.HTTP_200_OK,
    summary="Exchange cedula + OTP for a JWT",
    description=(
        "Validates the one-time password and returns a short-lived JWT. "
        "After a configurable number of failed attempts the account is "
        "temporarily locked."
    ),
    responses={
        401: {"description": "Invalid credentials or locked account"},
        429: {"description": "Too many requests"},
    },
)
async def login(
    payload: LoginRequest,
    auth_service: AuthServiceDep,
) -> LoginResponse:
    return await auth_service.login(payload.cedula, payload.temporary_password)
