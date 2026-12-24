"""
Accounts and login sessions.

There is no sign-up. One owner is defined by OWNER_USERNAME / OWNER_PASSWORD
and re-synced from them on every start, so changing the variable is also the
password reset. The owner creates and removes member accounts.

Session tokens are random and only their SHA-256 is stored, so a leaked
database does not leak usable sessions.
"""

import asyncio
import hashlib
import hmac
import logging
import re
import secrets
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Optional

from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError

from auth.passwords import DUMMY_HASH, hash_password, verify_password
from auth.throttle import LoginThrottle
from config import settings
from database.connection import AsyncSessionLocal, init_db
from database.models import AuthSession, User

logger = logging.getLogger(__name__)

OWNER = "owner"
MEMBER = "member"

USERNAME_PATTERN = re.compile(r"[a-z0-9][a-z0-9._@+-]{2,63}")
MIN_OWNER_PASSWORD_LENGTH = 12
MIN_ADMIN_KEY_LENGTH = 32
SESSION_CACHE_TTL_S = 30
MAX_CACHED_SESSIONS = 1000


@dataclass(frozen=True)
class Principal:
    id: int
    username: str
    role: str

    @property
    def is_owner(self) -> bool:
        return self.role == OWNER


LOCAL_PRINCIPAL = Principal(0, "local", OWNER)
ADMIN_KEY_PRINCIPAL = Principal(0, "admin-key", OWNER)


class InvalidCredentials(Exception):
    pass


class UsernameTaken(Exception):
    pass


class TooManyAttempts(Exception):
    def __init__(self, retry_after: int) -> None:
        super().__init__(retry_after)
        self.retry_after = retry_after


def normalise_username(username: str) -> str:
    return username.strip().lower()


def validate_auth_config() -> None:
    """Refuse to start with a configuration that would leave the app open."""
    problems = []
    if settings.ADMIN_API_KEY and len(settings.ADMIN_API_KEY) < MIN_ADMIN_KEY_LENGTH:
        problems.append(f"ADMIN_API_KEY must be at least {MIN_ADMIN_KEY_LENGTH} characters.")
    if settings.is_deployed and "*" in settings.cors_origins_list:
        problems.append("CORS_ORIGINS must list the frontend URL, not '*', when deployed.")
    if not settings.AUTH_ENABLED:
        if settings.is_deployed:
            problems.append("AUTH_ENABLED=false is only allowed for local development.")
    else:
        if len(settings.OWNER_PASSWORD) < MIN_OWNER_PASSWORD_LENGTH:
            problems.append(
                f"OWNER_PASSWORD must be set to at least {MIN_OWNER_PASSWORD_LENGTH} characters."
            )
        if not USERNAME_PATTERN.fullmatch(normalise_username(settings.OWNER_USERNAME)):
            problems.append("OWNER_USERNAME is not a valid username.")
    if problems:
        raise RuntimeError("Unsafe auth configuration: " + " ".join(problems))


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


class AuthService:
    def __init__(self) -> None:
        self.throttle = LoginThrottle()
        self._ready = False
        self._ready_lock = asyncio.Lock()
        # scrypt is deliberately expensive; bound how many run at once.
        self._hash_slots = asyncio.Semaphore(2)
        self._cache: dict[str, tuple[float, Principal]] = {}
        # Bumped on every revocation, so a lookup already in flight cannot
        # re-cache a session that was revoked while it ran.
        self._cache_generation = 0

    def _clear_cache(self) -> None:
        self._cache_generation += 1
        self._cache.clear()

    async def _verify(self, password: str, stored: str) -> bool:
        async with self._hash_slots:
            return await asyncio.to_thread(verify_password, password, stored)

    async def _hash(self, password: str) -> str:
        async with self._hash_slots:
            return await asyncio.to_thread(hash_password, password)

    async def ensure_ready(self) -> None:
        """Create tables and sync the owner. Retried at login if the database
        was unavailable at startup."""
        if self._ready:
            return
        async with self._ready_lock:
            if self._ready:
                return
            await init_db()
            if settings.AUTH_ENABLED:
                await self.sync_owner()
            self._ready = True

    async def sync_owner(self) -> None:
        username = normalise_username(settings.OWNER_USERNAME)
        async with AsyncSessionLocal() as db:
            former = select(User.id).where(User.role == OWNER, User.username != username)
            former_ids = (await db.execute(former)).scalars().all()
            if former_ids:
                await db.execute(delete(AuthSession).where(AuthSession.user_id.in_(former_ids)))
                await db.execute(delete(User).where(User.id.in_(former_ids)))

            user = (
                await db.execute(select(User).where(User.username == username))
            ).scalar_one_or_none()
            if user is None:
                db.add(User(
                    username=username,
                    role=OWNER,
                    password_hash=await self._hash(settings.OWNER_PASSWORD),
                ))
            else:
                user.role = OWNER
                if not await self._verify(settings.OWNER_PASSWORD, user.password_hash):
                    user.password_hash = await self._hash(settings.OWNER_PASSWORD)
                    await db.execute(delete(AuthSession).where(AuthSession.user_id == user.id))
                    logger.info("Owner password changed; existing owner sessions revoked.")
            await db.commit()
        self._clear_cache()

    # ── Sessions ──────────────────────────────────────────────────────────

    async def login(self, username: str, password: str, client: str) -> tuple[str, Principal]:
        username = normalise_username(username)
        retry_after = self.throttle.start_attempt(username, client)
        if retry_after:
            logger.warning("Login throttled for %r", username)
            raise TooManyAttempts(retry_after)
        try:
            token, principal = await self._create_session(username, password)
        except InvalidCredentials:
            logger.warning("Failed login for %r", username)
            raise
        except Exception:
            self.throttle.undo_attempt(username, client)
            raise
        self.throttle.succeeded(username, client)
        logger.info("Login: %r", username)
        return token, principal

    async def _create_session(self, username: str, password: str) -> tuple[str, Principal]:
        await self.ensure_ready()
        async with AsyncSessionLocal() as db:
            user = (
                await db.execute(select(User).where(User.username == username))
            ).scalar_one_or_none()
        checked_hash = user.password_hash if user else DUMMY_HASH
        if not await self._verify(password, checked_hash) or user is None:
            raise InvalidCredentials()

        token = secrets.token_urlsafe(32)
        now = datetime.now(timezone.utc)
        async with AsyncSessionLocal() as db:
            # Lock the row and re-read it: the account may have been removed or
            # reset while the password was being checked.
            current = (
                await db.execute(
                    select(User.password_hash).where(User.id == user.id).with_for_update()
                )
            ).scalar_one_or_none()
            if current != checked_hash:
                raise InvalidCredentials()
            await db.execute(delete(AuthSession).where(AuthSession.expires_at <= now))
            db.add(AuthSession(
                token_hash=_hash_token(token),
                user_id=user.id,
                expires_at=now + timedelta(days=settings.SESSION_DAYS),
            ))
            await db.commit()
        return token, Principal(user.id, user.username, user.role)

    async def resolve_session(self, token: Optional[str]) -> Optional[Principal]:
        """Return who a session token belongs to, or None. Raises if the
        database is unavailable and the answer is not cached."""
        if not token or len(token) > 128:
            return None
        token_hash = _hash_token(token)
        cached = self._cache.get(token_hash)
        if cached and cached[0] > time.monotonic():
            return cached[1]

        generation = self._cache_generation
        async with AsyncSessionLocal() as db:
            user = (
                await db.execute(
                    select(User)
                    .join(AuthSession, AuthSession.user_id == User.id)
                    .where(
                        AuthSession.token_hash == token_hash,
                        AuthSession.expires_at > datetime.now(timezone.utc),
                    )
                )
            ).scalar_one_or_none()
        if user is None:
            self._cache.pop(token_hash, None)
            return None
        principal = Principal(user.id, user.username, user.role)
        if generation == self._cache_generation:
            if len(self._cache) >= MAX_CACHED_SESSIONS:
                self._cache.clear()
            self._cache[token_hash] = (time.monotonic() + SESSION_CACHE_TTL_S, principal)
        return principal

    async def logout(self, token: Optional[str]) -> None:
        if not token:
            return
        async with AsyncSessionLocal() as db:
            await db.execute(delete(AuthSession).where(AuthSession.token_hash == _hash_token(token)))
            await db.commit()
        self._clear_cache()

    # ── Accounts (owner only) ─────────────────────────────────────────────

    async def list_users(self) -> list[User]:
        async with AsyncSessionLocal() as db:
            return list((await db.execute(select(User).order_by(User.id))).scalars().all())

    async def create_member(self, username: str) -> tuple[User, str]:
        password = secrets.token_urlsafe(15)
        user = User(
            username=normalise_username(username),
            role=MEMBER,
            password_hash=await self._hash(password),
        )
        async with AsyncSessionLocal() as db:
            db.add(user)
            try:
                await db.commit()
            except IntegrityError:
                raise UsernameTaken()
            await db.refresh(user)
        return user, password

    async def reset_member_password(self, user_id: int) -> Optional[tuple[User, str]]:
        password = secrets.token_urlsafe(15)
        password_hash = await self._hash(password)
        async with AsyncSessionLocal() as db:
            user = await self._get_member(db, user_id)
            if user is None:
                return None
            user.password_hash = password_hash
            await db.execute(delete(AuthSession).where(AuthSession.user_id == user_id))
            await db.commit()
        self._clear_cache()
        return user, password

    async def remove_member(self, user_id: int) -> bool:
        async with AsyncSessionLocal() as db:
            user = await self._get_member(db, user_id)
            if user is None:
                return False
            await db.execute(delete(AuthSession).where(AuthSession.user_id == user_id))
            await db.delete(user)
            await db.commit()
        self._clear_cache()
        return True

    @staticmethod
    async def _get_member(db, user_id: int) -> Optional[User]:
        """The owner is managed through environment variables, never here."""
        return (
            await db.execute(
                select(User).where(User.id == user_id, User.role == MEMBER).with_for_update()
            )
        ).scalar_one_or_none()


def is_admin_key(candidate: Optional[str]) -> bool:
    if not candidate or not settings.ADMIN_API_KEY:
        return False
    return hmac.compare_digest(candidate.encode(), settings.ADMIN_API_KEY.encode())


auth_service = AuthService()
