"""Access control tests, run against the real app and its real route table."""

import re
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from sqlalchemy import select, update
from starlette.websockets import WebSocketDisconnect

import main
from auth import throttle
from auth.middleware import PUBLIC_ROUTES
from auth.passwords import hash_password, verify_password
from auth.service import auth_service, validate_auth_config
from config import settings
from database.connection import AsyncSessionLocal, engine
from database.models import AuthSession, Base, User

OWNER = {"username": "boss", "password": "owner-test-password"}
ADMIN_KEY = {"X-Admin-Key": "test-admin-key-0123456789-0123456789"}
COOKIE = "btc_session"


@pytest.fixture(autouse=True)
async def fresh_database():
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    auth_service.throttle.reset()
    auth_service._ready = True
    await auth_service.sync_owner()
    main._release_research_slot()


def new_client() -> TestClient:
    return TestClient(main.app)


def login(username: str, password: str) -> TestClient:
    client = new_client()
    response = client.post("/api/auth/login", json={"username": username, "password": password})
    assert response.status_code == 200, response.text
    return client


@pytest.fixture
def owner() -> TestClient:
    return login(**OWNER)


@pytest.fixture
def member(owner) -> TestClient:
    created = owner.post("/api/users", json={"username": "friend"}).json()
    return login("friend", created["password"])


def api_routes() -> list[tuple[str, str]]:
    return [
        (method, re.sub(r"\{.*?\}", "1", route.path))
        for route in main.app.routes
        if isinstance(route, APIRoute)
        for method in route.methods
    ]


# ── Default deny ──────────────────────────────────────────────────────────────


@pytest.mark.parametrize("method,path", [r for r in api_routes() if r not in PUBLIC_ROUTES])
def test_every_route_needs_login(method, path):
    assert new_client().request(method, path).status_code == 401


def test_public_routes_are_only_the_expected_ones():
    assert PUBLIC_ROUTES == {
        ("GET", "/health"), ("POST", "/api/auth/login"), ("POST", "/api/auth/logout"),
    }


def test_health_reveals_only_status(monkeypatch):
    monkeypatch.setattr(main, "_startup_ready", True)
    assert new_client().get("/health").json() == {"status": "ok"}


@pytest.mark.parametrize("method,path", [
    r for r in api_routes()
    if r[1].startswith(("/api/admin/", "/api/users")) or r == ("POST", "/api/levels")
])
def test_members_cannot_use_owner_routes(member, method, path):
    assert member.request(method, path).status_code == 403


def test_member_can_read_dashboard(member):
    assert member.get("/api/levels").status_code == 200
    assert member.get("/api/auth/me").json() == {"username": "friend", "role": "member"}


# ── Login ─────────────────────────────────────────────────────────────────────


def test_login_cookie_is_locked_down():
    response = new_client().post("/api/auth/login", json=OWNER)
    cookie = response.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie
    assert response.json() == {"username": "boss", "role": "owner"}


def test_deployed_cookie_is_secure_and_host_only(monkeypatch):
    monkeypatch.setattr(settings, "RAILWAY_PROJECT_ID", "abc")
    cookie = new_client().post("/api/auth/login", json=OWNER).headers["set-cookie"]
    assert cookie.startswith("__Host-btc_session=")
    assert "Secure" in cookie and "Path=/" in cookie and "Domain" not in cookie


def test_wrong_password_and_unknown_user_look_the_same():
    client = new_client()
    wrong = client.post("/api/auth/login", json={**OWNER, "password": "nope"})
    unknown = client.post("/api/auth/login", json={"username": "ghost", "password": "nope"})
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json()


def test_login_is_throttled_per_client():
    client = new_client()
    bad = {**OWNER, "password": "nope"}
    for _ in range(throttle.MAX_PER_CLIENT):
        assert client.post("/api/auth/login", json=bad).status_code == 401
    blocked = client.post("/api/auth/login", json=OWNER)
    assert blocked.status_code == 429 and int(blocked.headers["retry-after"]) > 0
    elsewhere = client.post("/api/auth/login", json=OWNER, headers={"X-Forwarded-For": "9.9.9.9"})
    assert elsewhere.status_code == 200


def test_forged_addresses_still_hit_the_username_limit(monkeypatch):
    monkeypatch.setattr(throttle, "MAX_PER_USERNAME", 3)
    client = new_client()
    codes = [
        client.post(
            "/api/auth/login",
            json={**OWNER, "password": "nope"},
            headers={"X-Forwarded-For": f"10.0.0.{i}"},
        ).status_code
        for i in range(4)
    ]
    assert codes == [401, 401, 401, 429]


def test_logout_ends_the_session(owner):
    token = owner.cookies[COOKIE]
    assert owner.post("/api/auth/logout").status_code == 200
    replay = new_client()
    replay.cookies.set(COOKIE, token)
    assert replay.get("/api/auth/me").status_code == 401


async def test_expired_session_is_rejected(owner):
    async with AsyncSessionLocal() as db:
        await db.execute(
            update(AuthSession).values(expires_at=datetime.now(timezone.utc) - timedelta(seconds=1))
        )
        await db.commit()
    auth_service._clear_cache()
    assert owner.get("/api/auth/me").status_code == 401


async def test_only_hashes_are_stored(owner):
    async with AsyncSessionLocal() as db:
        session = (await db.execute(select(AuthSession))).scalar_one()
        user = (await db.execute(select(User))).scalar_one()
    assert session.token_hash != owner.cookies[COOKIE]
    assert OWNER["password"] not in user.password_hash


def test_password_hash_round_trip():
    stored = hash_password("pässword")
    assert verify_password("pässword", stored)
    assert not verify_password("password", stored)
    assert not verify_password("password", "garbage")


# ── Accounts ──────────────────────────────────────────────────────────────────


def test_removing_a_member_revokes_access_immediately(owner, member):
    assert member.get("/api/auth/me").status_code == 200
    user_id = next(u["id"] for u in owner.get("/api/users").json() if u["username"] == "friend")
    assert owner.delete(f"/api/users/{user_id}").status_code == 204
    assert member.get("/api/auth/me").status_code == 401
    assert owner.get("/api/auth/me").status_code == 200


def test_reset_replaces_password_and_logs_out(owner, member):
    user_id = next(u["id"] for u in owner.get("/api/users").json() if u["username"] == "friend")
    new_password = owner.post(f"/api/users/{user_id}/reset-password").json()["password"]
    assert member.get("/api/auth/me").status_code == 401
    login("friend", new_password)


def test_owner_account_cannot_be_removed_or_reset(owner):
    owner_id = owner.get("/api/users").json()[0]["id"]
    assert owner.delete(f"/api/users/{owner_id}").status_code == 404
    assert owner.post(f"/api/users/{owner_id}/reset-password").status_code == 404


def test_usernames_are_unique_and_validated(owner, member):
    assert owner.post("/api/users", json={"username": "FRIEND"}).status_code == 409
    assert owner.post("/api/users", json={"username": "a b"}).status_code == 422


def test_user_list_never_contains_hashes(owner):
    assert "hash" not in owner.get("/api/users").text


async def test_changing_owner_password_logs_owner_out(owner, monkeypatch):
    monkeypatch.setattr(settings, "OWNER_PASSWORD", "a-brand-new-password")
    await auth_service.sync_owner()
    assert owner.get("/api/auth/me").status_code == 401
    login("boss", "a-brand-new-password")


async def test_renaming_owner_removes_the_old_owner(owner, monkeypatch):
    monkeypatch.setattr(settings, "OWNER_USERNAME", "newboss")
    await auth_service.sync_owner()
    assert owner.get("/api/auth/me").status_code == 401
    users = login("newboss", OWNER["password"]).get("/api/users").json()
    assert [u["username"] for u in users] == ["newboss"]


# ── Admin key ─────────────────────────────────────────────────────────────────


def test_admin_key_opens_admin_routes_only():
    client = new_client()
    assert client.get("/api/admin/param-sweep/status", headers=ADMIN_KEY).status_code == 200
    assert client.get("/api/users", headers=ADMIN_KEY).status_code == 401
    wrong = {"X-Admin-Key": "x" * 36}
    assert client.get("/api/admin/param-sweep/status", headers=wrong).status_code == 401


def test_empty_admin_key_never_matches(monkeypatch):
    monkeypatch.setattr(settings, "ADMIN_API_KEY", "")
    response = new_client().get("/api/admin/param-sweep/status", headers={"X-Admin-Key": ""})
    assert response.status_code == 401


# ── Cross-site requests and WebSocket ─────────────────────────────────────────


def test_foreign_origin_cannot_change_state(owner):
    evil = {"Origin": "https://evil.example"}
    good = {"Origin": "https://app.example"}
    assert owner.post("/api/levels", json=[1.0], headers=evil).status_code == 403
    assert owner.post("/api/levels", json=[], headers=good).status_code == 200


def test_websocket_needs_login():
    with pytest.raises(WebSocketDisconnect):
        with new_client().websocket_connect("/ws"):
            pass


def test_websocket_rejects_foreign_origin(owner):
    with pytest.raises(WebSocketDisconnect):
        with owner.websocket_connect("/ws", headers={"Origin": "https://evil.example"}):
            pass


def test_open_websocket_closes_after_logout(owner, monkeypatch):
    monkeypatch.setattr(main, "WS_PING_INTERVAL_S", 0.2)
    with owner.websocket_connect("/ws") as ws:
        assert ws.receive_json() == {"type": "ping"}
        owner.post("/api/auth/logout")
        with pytest.raises(WebSocketDisconnect) as closed:
            for _ in range(5):
                ws.receive_json()
    assert closed.value.code == 4401


# ── Research slot ─────────────────────────────────────────────────────────────


def test_only_one_research_job_at_a_time(owner, member):
    assert main._try_take_research_slot()
    assert member.get("/api/backtest").status_code == 429
    assert member.get("/api/backtest/deadzone").status_code == 429
    assert owner.post("/api/admin/quick-sweep").status_code == 429
    assert owner.post("/api/admin/param-sweep").json()["status"] == "busy"
    main._release_research_slot()
    assert member.get("/api/backtest").status_code == 404  # no candles stored
    assert not main._research_slot_taken


# ── Configuration ─────────────────────────────────────────────────────────────


@pytest.mark.parametrize("changes", [
    {"OWNER_PASSWORD": ""},
    {"OWNER_PASSWORD": "short"},
    {"OWNER_USERNAME": "no spaces allowed"},
    {"ADMIN_API_KEY": "short"},
    {"APP_ENV": "production", "AUTH_ENABLED": False},
    {"RAILWAY_PROJECT_ID": "abc", "AUTH_ENABLED": False},
    {"RAILWAY_PROJECT_ID": "abc", "CORS_ORIGINS": "*"},
])
def test_unsafe_configuration_refuses_to_start(monkeypatch, changes):
    for name, value in changes.items():
        monkeypatch.setattr(settings, name, value)
    with pytest.raises(RuntimeError):
        validate_auth_config()


def test_safe_configurations_start(monkeypatch):
    validate_auth_config()
    monkeypatch.setattr(settings, "RAILWAY_PROJECT_ID", "abc")
    validate_auth_config()


def test_auth_can_be_disabled_locally(monkeypatch):
    monkeypatch.setattr(settings, "AUTH_ENABLED", False)
    validate_auth_config()
    assert new_client().get("/api/auth/me").json() == {"username": "local", "role": "owner"}
