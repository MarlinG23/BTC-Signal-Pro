"""Login, logout and account management endpoints."""

import logging

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.exc import SQLAlchemyError

from auth.service import (
    USERNAME_PATTERN,
    InvalidCredentials,
    Principal,
    TooManyAttempts,
    UsernameTaken,
    auth_service,
    normalise_username,
)
from config import settings
from database.models import User

logger = logging.getLogger(__name__)
router = APIRouter()


class LoginRequest(BaseModel):
    username: str = Field(max_length=64)
    password: str = Field(max_length=256)


class NewMember(BaseModel):
    username: str = Field(max_length=64)

    @field_validator("username")
    @classmethod
    def valid_username(cls, value: str) -> str:
        value = normalise_username(value)
        if not USERNAME_PATTERN.fullmatch(value):
            raise ValueError("invalid username")
        return value


def _client_address(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for", "").split(",")[0].strip()
    return (forwarded or (request.client.host if request.client else "unknown"))[:64]


def _user_to_dict(user: User) -> dict:
    return {
        "id": user.id,
        "username": user.username,
        "role": user.role,
        "created_at": user.created_at.isoformat() if user.created_at else None,
    }


@router.post("/api/auth/login")
async def login(body: LoginRequest, request: Request, response: Response):
    try:
        token, principal = await auth_service.login(
            body.username, body.password, _client_address(request)
        )
    except InvalidCredentials:
        raise HTTPException(status_code=401, detail="Wrong username or password.")
    except TooManyAttempts as exc:
        raise HTTPException(
            status_code=429,
            detail="Too many login attempts. Try again in a few minutes.",
            headers={"Retry-After": str(exc.retry_after)},
        )
    except (SQLAlchemyError, OSError) as exc:
        logger.error("Login failed, database unavailable: %s", exc)
        raise HTTPException(
            status_code=503, detail="Login service unavailable. Try again shortly."
        )
    response.set_cookie(
        settings.session_cookie_name,
        token,
        max_age=settings.SESSION_DAYS * 86400,
        path="/",
        secure=settings.is_deployed,
        httponly=True,
        samesite="strict",
    )
    return {"username": principal.username, "role": principal.role}


@router.post("/api/auth/logout")
async def logout(request: Request, response: Response):
    await auth_service.logout(request.cookies.get(settings.session_cookie_name))
    response.delete_cookie(
        settings.session_cookie_name,
        path="/",
        secure=settings.is_deployed,
        httponly=True,
        samesite="strict",
    )
    return {"status": "ok"}


@router.get("/api/auth/me")
async def me(request: Request):
    principal: Principal = request.state.principal
    return {"username": principal.username, "role": principal.role}


@router.get("/api/users")
async def list_users():
    return [_user_to_dict(u) for u in await auth_service.list_users()]


@router.post("/api/users", status_code=201)
async def create_user(body: NewMember):
    """Create a member. The generated password is returned once, never stored."""
    try:
        user, password = await auth_service.create_member(body.username)
    except UsernameTaken:
        raise HTTPException(status_code=409, detail="That username already exists.")
    return {**_user_to_dict(user), "password": password}


@router.post("/api/users/{user_id}/reset-password")
async def reset_password(user_id: int):
    result = await auth_service.reset_member_password(user_id)
    if result is None:
        raise HTTPException(status_code=404, detail="Member not found.")
    user, password = result
    return {**_user_to_dict(user), "password": password}


@router.delete("/api/users/{user_id}", status_code=204)
async def remove_user(user_id: int):
    if not await auth_service.remove_member(user_id):
        raise HTTPException(status_code=404, detail="Member not found.")
