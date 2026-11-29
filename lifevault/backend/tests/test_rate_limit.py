from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import jwt
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.requests import Request
import pytest

from app.config import settings
from app.main import app as lifevault_app
from app.rate_limit import InMemoryRateLimiter, RateLimitMiddleware, client_ip
from app.startup import validate_rate_limit_worker_configuration


def _config(**overrides):
    values = {
        "api_v1_prefix": "/api/v1",
        "trusted_proxy_ips": "",
        "rate_limit_anonymous_requests": 100,
        "rate_limit_authenticated_requests": 100,
        "rate_limit_window_seconds": 60,
        "rate_limit_login_requests": 100,
        "rate_limit_login_window_seconds": 60,
        "rate_limit_registration_requests": 100,
        "rate_limit_registration_window_seconds": 3600,
        "rate_limit_recovery_requests": 100,
        "rate_limit_recovery_window_seconds": 3600,
        "rate_limit_mfa_requests": 100,
        "rate_limit_mfa_window_seconds": 300,
        "rate_limit_resource_requests": 100,
        "rate_limit_resource_window_seconds": 60,
        "rate_limit_max_entries": 100,
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def _test_app(config, limiter):
    app = FastAPI()
    app.add_middleware(RateLimitMiddleware, config=config, limiter=limiter)

    @app.post("/api/v1/auth/login")
    def login():
        return {"ok": True}

    @app.get("/api/v1/profile")
    def profile():
        return {"ok": True}

    @app.post("/api/v1/backups")
    def upload():
        return {"ok": True}

    return app


def _token(subject):
    return jwt.encode(
        {"sub": str(subject), "exp": datetime.now(timezone.utc) + timedelta(minutes=5)},
        settings.jwt_secret,
        algorithm=settings.jwt_algorithm,
    )


def _request(peer, forwarded=""):
    headers = []
    if forwarded:
        headers.append((b"x-forwarded-for", forwarded.encode()))
    return Request({
        "type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1",
        "method": "GET", "scheme": "http", "path": "/", "raw_path": b"/",
        "query_string": b"", "headers": headers, "client": (peer, 1234),
        "server": ("testserver", 80),
    })


def test_counter_limits_expires_and_isolates_identities():
    limiter = InMemoryRateLimiter()
    assert limiter.consume("login", "ip:a", 2, 10, now=5) == (True, 10)
    assert limiter.consume("login", "ip:a", 2, 10, now=6)[0]
    allowed, retry_after = limiter.consume("login", "ip:a", 2, 10, now=7)
    assert not allowed
    assert retry_after == 8
    assert limiter.consume("login", "ip:b", 2, 10, now=7)[0]
    assert limiter.consume("login", "ip:a", 2, 10, now=15)[0]


def test_authentication_endpoint_returns_429_and_retry_after(caplog):
    clock = {"now": 10.0}
    limiter = InMemoryRateLimiter(clock=lambda: clock["now"])
    config = _config(rate_limit_login_requests=1, rate_limit_login_window_seconds=5)
    with TestClient(_test_app(config, limiter)) as client:
        assert client.post("/api/v1/auth/login").status_code == 200
        blocked = client.post("/api/v1/auth/login", json={
            "email": "private@example.com", "password": "secret-password", "code": "123456",
        })
    assert blocked.status_code == 429
    assert int(blocked.headers["retry-after"]) >= 1
    assert blocked.json() == {"detail": "Too many requests. Please try again later."}
    assert "request_rate_limited bucket=login" in caplog.text
    assert "secret-password" not in caplog.text
    assert "123456" not in caplog.text
    clock["now"] = 15.0
    with TestClient(_test_app(config, limiter)) as client:
        assert client.post("/api/v1/auth/login").status_code == 200


def test_authenticated_limits_are_per_user_and_resource_routes_are_limited(monkeypatch):
    monkeypatch.setattr(settings, "jwt_secret", "rate-limit-test-secret-32-bytes-minimum")
    monkeypatch.setattr(settings, "jwt_algorithm", "HS256")
    limiter = InMemoryRateLimiter()
    config = _config(rate_limit_authenticated_requests=1, rate_limit_resource_requests=1)
    with TestClient(_test_app(config, limiter)) as client:
        first_user = {"Authorization": f"Bearer {_token('user-a')}"}
        second_user = {"Authorization": f"Bearer {_token('user-b')}"}
        assert client.get("/api/v1/profile", headers=first_user).status_code == 200
        assert client.get("/api/v1/profile", headers=first_user).status_code == 429
        assert client.get("/api/v1/profile", headers=second_user).status_code == 200

        resource_config = _config(rate_limit_resource_requests=1)
        resource_limiter = InMemoryRateLimiter()
        resource_client = TestClient(_test_app(resource_config, resource_limiter))
        assert resource_client.post("/api/v1/backups", headers=first_user).status_code == 200
        assert resource_client.post("/api/v1/backups", headers=first_user).status_code == 429
        assert resource_client.post("/api/v1/backups", headers=second_user).status_code == 200


def test_forwarded_ip_is_ignored_unless_peer_is_trusted():
    spoofed = _request("198.51.100.10", "203.0.113.9")
    assert client_ip(spoofed, "") == "198.51.100.10"
    assert client_ip(spoofed, "10.0.0.0/8") == "198.51.100.10"

    proxied = _request("10.0.0.2", "203.0.113.9, 10.0.0.1")
    assert client_ip(proxied, "10.0.0.0/8") == "203.0.113.9"


def test_worker_guard_rejects_multi_worker_environment(monkeypatch):
    for name in ("WEB_CONCURRENCY", "UVICORN_WORKERS", "GUNICORN_CMD_ARGS"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("WEB_CONCURRENCY", "2")
    with pytest.raises(RuntimeError, match="exactly one API worker"):
        validate_rate_limit_worker_configuration()

    monkeypatch.setenv("WEB_CONCURRENCY", "1")
    monkeypatch.setenv("GUNICORN_CMD_ARGS", "--workers 2")
    with pytest.raises(RuntimeError, match="exactly one API worker"):
        validate_rate_limit_worker_configuration()


def test_worker_guard_accepts_one_worker_or_unset(monkeypatch):
    for name in ("WEB_CONCURRENCY", "UVICORN_WORKERS", "GUNICORN_CMD_ARGS"):
        monkeypatch.delenv(name, raising=False)
    validate_rate_limit_worker_configuration()
    monkeypatch.setenv("WEB_CONCURRENCY", "1")
    monkeypatch.setenv("GUNICORN_CMD_ARGS", "--workers 1")
    validate_rate_limit_worker_configuration()


def test_application_startup_rejects_multiple_workers_before_initialization(monkeypatch):
    for name in ("WEB_CONCURRENCY", "UVICORN_WORKERS", "GUNICORN_CMD_ARGS"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("WEB_CONCURRENCY", "2")
    with pytest.raises(RuntimeError, match="exactly one API worker"):
        with TestClient(lifevault_app):
            pass
