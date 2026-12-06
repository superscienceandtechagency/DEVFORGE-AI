from __future__ import annotations

import hashlib
import hmac
import secrets
import threading
import time
from datetime import UTC, datetime, timedelta

from devforge_api.store import Store

MIN_PASSWORD_LENGTH = 32
MAX_SESSION_TTL_SECONDS = 604_800
LOGIN_FAILURE_LIMIT = 5
LOGIN_LOCKOUT_SECONDS = 900


class AuthenticationRejected(Exception):
    pass


class AuthenticationThrottled(Exception):
    pass


class AuthService:
    def __init__(self, store: Store, password: str, session_ttl_seconds: int) -> None:
        if len(password) < MIN_PASSWORD_LENGTH:
            raise RuntimeError(
                "DEVFORGE_AUTH_PASSWORD must contain at least 32 characters; "
                "generate one with a cryptographically secure random source"
            )
        if not 300 <= session_ttl_seconds <= MAX_SESSION_TTL_SECONDS:
            raise RuntimeError(
                "DEVFORGE_SESSION_TTL_SECONDS must be between 300 and 604800"
            )
        self.store = store
        self.password = password.encode("utf-8")
        self.session_ttl_seconds = session_ttl_seconds
        self.failures = 0
        self.locked_until = 0.0
        self.login_lock = threading.Lock()

    @staticmethod
    def token_digest(token: str) -> str:
        return hashlib.sha256(token.encode("ascii")).hexdigest()

    def login(self, password: str) -> tuple[str, datetime]:
        with self.login_lock:
            now = time.monotonic()
            if now < self.locked_until:
                raise AuthenticationThrottled
            if not hmac.compare_digest(self.password, password.encode("utf-8")):
                self.failures += 1
                if self.failures >= LOGIN_FAILURE_LIMIT:
                    self.failures = 0
                    self.locked_until = now + LOGIN_LOCKOUT_SECONDS
                    raise AuthenticationThrottled
                raise AuthenticationRejected
            self.failures = 0
            self.locked_until = 0.0

        token = secrets.token_urlsafe(32)
        created_at = datetime.now(UTC)
        expires_at = created_at + timedelta(seconds=self.session_ttl_seconds)
        self.store.create_auth_session(
            self.token_digest(token),
            created_at.isoformat(),
            expires_at.isoformat(),
        )
        return token, expires_at

    def is_authenticated(self, token: str | None) -> bool:
        if not token or len(token) > 128:
            return False
        try:
            digest = self.token_digest(token)
        except UnicodeEncodeError:
            return False
        return self.store.has_auth_session(digest, datetime.now(UTC).isoformat())

    def logout(self, token: str | None) -> None:
        if token and len(token) <= 128:
            try:
                self.store.delete_auth_session(self.token_digest(token))
            except UnicodeEncodeError:
                return
