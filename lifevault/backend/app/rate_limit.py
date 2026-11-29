"""Process-local request throttling for public and authenticated API traffic."""

from __future__ import annotations

import ipaddress
import logging
import math
import re
import threading
import time
from typing import Any

import jwt
from starlette.requests import Request
from starlette.responses import JSONResponse

from .config import settings
from .security import decode_access_token_claims

logger = logging.getLogger("lifevault.rate_limit")


class InMemoryRateLimiter:
    """Thread-safe fixed-window counters with bounded, expiring state."""

    def __init__(self, max_entries: int = 50_000, clock=time.monotonic) -> None:
        self.max_entries = max(1, int(max_entries))
        self._clock = clock
        self._counts: dict[tuple[str, str], tuple[float, int]] = {}
        self._lock = threading.Lock()
        self._operations = 0

    def reset(self) -> None:
        with self._lock:
            self._counts.clear()
            self._operations = 0

    def consume(
        self,
        bucket: str,
        identity: str,
        limit: int,
        window_seconds: int,
        *,
        now: float | None = None,
    ) -> tuple[bool, int]:
        current = self._clock() if now is None else now
        window = max(1, int(window_seconds))
        allowed_count = max(0, int(limit))
        key = (bucket, identity)

        with self._lock:
            self._operations += 1
            existing = self._counts.get(key)
            if existing is not None and current >= existing[0]:
                del self._counts[key]
                existing = None

            if self._operations % 256 == 0 or len(self._counts) >= self.max_entries:
                expired = [k for k, (expiry, _) in self._counts.items() if current >= expiry]
                for expired_key in expired:
                    del self._counts[expired_key]
                existing = self._counts.get(key)

            if existing is None:
                if len(self._counts) >= self.max_entries:
                    earliest_expiry = min(expiry for expiry, _ in self._counts.values())
                    return False, max(1, math.ceil(earliest_expiry - current))
                reset_at, count = current + window, 0
            else:
                reset_at, count = existing

            if count >= allowed_count:
                return False, max(1, math.ceil(reset_at - current))
            self._counts[key] = (reset_at, count + 1)
            return True, max(1, math.ceil(reset_at - current))


def _trusted_networks(raw: str) -> tuple[ipaddress.IPv4Network | ipaddress.IPv6Network, ...]:
    networks = []
    for item in raw.split(","):
        item = item.strip()
        if not item:
            continue
        try:
            networks.append(ipaddress.ip_network(item, strict=False))
        except ValueError:
            # An invalid entry must never cause a proxy header to be trusted.
            continue
    return tuple(networks)


def _is_trusted(address: str, networks: tuple[Any, ...]) -> bool:
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return False
    return any(ip.version == network.version and ip in network for network in networks)


def client_ip(request: Request, trusted_proxy_ips: str = "") -> str:
    """Return the peer address, honoring X-Forwarded-For only from trusted peers."""

    peer = request.client.host if request.client else "unknown"
    networks = _trusted_networks(trusted_proxy_ips)
    if not networks or not _is_trusted(peer, networks):
        return peer

    forwarded = request.headers.get("x-forwarded-for", "")
    chain: list[str] = []
    for value in forwarded.split(","):
        candidate = value.strip()
        try:
            chain.append(str(ipaddress.ip_address(candidate)))
        except ValueError:
            continue

    current = peer
    for candidate in reversed(chain):
        if not _is_trusted(current, networks):
            break
        current = candidate
    return current


def _identity(request: Request, config: Any) -> tuple[str, str]:
    authorization = request.headers.get("authorization", "")
    if authorization.lower().startswith("bearer "):
        try:
            claims = decode_access_token_claims(authorization[7:].strip())
            return "user", str(claims["sub"])
        except (jwt.InvalidTokenError, KeyError, TypeError, ValueError):
            pass

    # Agent credentials have no verifiable owner claim at middleware time.
    # Keep them on the IP bucket rather than trusting caller-controlled tokens.
    return "ip", client_ip(request, config.trusted_proxy_ips)


def _special_bucket(path: str, method: str, prefix: str, config: Any) -> tuple[str, int, int] | None:
    relative = path[len(prefix):] if path.startswith(prefix) else path
    if relative == "/auth/login":
        return "login", config.rate_limit_login_requests, config.rate_limit_login_window_seconds
    if relative == "/auth/register":
        return "registration", config.rate_limit_registration_requests, config.rate_limit_registration_window_seconds
    if relative == "/auth/recover":
        return "recovery", config.rate_limit_recovery_requests, config.rate_limit_recovery_window_seconds
    if relative.startswith("/security/mfa/"):
        return "mfa", config.rate_limit_mfa_requests, config.rate_limit_mfa_window_seconds

    is_backup = relative.startswith("/backups/") or relative == "/backups"
    expensive = (
        (method == "POST" and relative in {"/backups", "/backups/readiness"})
        or (method == "GET" and relative in {"/backups/export", "/backups/encrypted-local-export"})
        or "/upload-sessions" in relative
        or (method == "POST" and relative.endswith("/verify"))
        or (method == "GET" and relative.endswith("/download"))
        or (method == "POST" and relative.endswith("/restore"))
        or (method == "POST" and relative.endswith("/drills/start"))
    )
    if expensive and (is_backup or relative.endswith("/drills/start")):
        return "resource", config.rate_limit_resource_requests, config.rate_limit_resource_window_seconds
    return None


class RateLimitMiddleware:
    def __init__(self, app, config=settings, limiter: InMemoryRateLimiter | None = None):
        self.app = app
        self.config = config
        self.limiter = limiter or InMemoryRateLimiter(config.rate_limit_max_entries)
        self.prefix = config.api_v1_prefix.rstrip("/")

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["method"] == "OPTIONS":
            await self.app(scope, receive, send)
            return

        request = Request(scope, receive=receive)
        kind, value = _identity(request, self.config)
        if kind == "user":
            global_limit = self.config.rate_limit_authenticated_requests
        else:
            global_limit = self.config.rate_limit_anonymous_requests

        allowed, retry_after = self.limiter.consume(
            "global", f"{kind}:{value}", global_limit,
            self.config.rate_limit_window_seconds,
        )
        limited_bucket = "global"
        if allowed:
            special = _special_bucket(request.url.path.rstrip("/"), request.method, self.prefix, self.config)
            if special:
                bucket, limit, window = special
                allowed, retry_after = self.limiter.consume(bucket, f"{kind}:{value}", limit, window)
                limited_bucket = bucket

        if not allowed:
            logger.warning("request_rate_limited bucket=%s identity_type=%s", limited_bucket, kind)
            response = JSONResponse(
                {"detail": "Too many requests. Please try again later."},
                status_code=429,
                headers={"Retry-After": str(retry_after)},
            )
            await response(scope, receive, send)
            return

        await self.app(scope, receive, send)


rate_limiter = InMemoryRateLimiter(settings.rate_limit_max_entries)
