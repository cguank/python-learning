from __future__ import annotations

from functools import lru_cache
import logging
from threading import RLock
import time
from typing import Protocol

from app.core.config import settings

logger = logging.getLogger(__name__)


def _short_id(value: str | None) -> str:
    if value is None:
        return "-"
    return value[:8]


class RefreshTokenInvalidError(Exception):
    pass


class RefreshTokenReplayError(Exception):
    pass


class TokenSessionStore(Protocol):
    def start_session(
        self,
        *,
        user_id: str,
        sid: str,
        refresh_jti: str,
        ttl_seconds: int,
    ) -> None:
        ...

    def is_session_active(self, *, user_id: str, sid: str) -> bool:
        ...

    def rotate_refresh_token(
        self,
        *,
        user_id: str,
        sid: str,
        old_jti: str,
        new_jti: str,
        ttl_seconds: int,
    ) -> None:
        ...

    def revoke_session(self, *, user_id: str, sid: str) -> None:
        ...

    def revoke_user_session(self, *, user_id: str) -> None:
        ...


class RedisTokenSessionStore:
    _ROTATE_SCRIPT = """
local user_key = KEYS[1]
local session_key = KEYS[2]
local old_rt_key = KEYS[3]
local new_rt_key = KEYS[4]
local user_id = ARGV[1]
local sid = ARGV[2]
local active_value = ARGV[3]
local used_value = ARGV[4]
local ttl = tonumber(ARGV[5])

local current_sid = redis.call("GET", user_key)
local session_user = redis.call("GET", session_key)
if current_sid ~= sid or session_user ~= user_id then
  return "invalid_session"
end

local old_value = redis.call("GET", old_rt_key)
if old_value == used_value then
  redis.call("DEL", session_key)
  if current_sid == sid then
    redis.call("DEL", user_key)
  end
  return "replay"
end

if old_value ~= active_value then
  return "invalid_token"
end

redis.call("SET", old_rt_key, used_value, "EX", ttl)
redis.call("SET", new_rt_key, active_value, "EX", ttl)
redis.call("EXPIRE", user_key, ttl)
redis.call("EXPIRE", session_key, ttl)
return "ok"
"""

    _REVOKE_SCRIPT = """
local user_key = KEYS[1]
local session_key = KEYS[2]
local sid = ARGV[1]

if redis.call("GET", user_key) == sid then
  redis.call("DEL", user_key)
end
redis.call("DEL", session_key)
return "ok"
"""

    _REVOKE_USER_SCRIPT = """
local user_key = KEYS[1]
local session_key_prefix = ARGV[1]

local sid = redis.call("GET", user_key)
if sid then
  redis.call("DEL", session_key_prefix .. sid)
  redis.call("DEL", user_key)
end
return "ok"
"""

    def __init__(self, redis_url: str, key_prefix: str) -> None:
        try:
            import redis
        except ImportError as exc:
            raise RuntimeError("Install the redis package to use Redis sessions") from exc

        self.client = redis.Redis.from_url(redis_url, decode_responses=True)
        self.key_prefix = key_prefix
        logger.info("redis token session store initialized key_prefix=%s", key_prefix)

    def start_session(
        self,
        *,
        user_id: str,
        sid: str,
        refresh_jti: str,
        ttl_seconds: int,
    ) -> None:
        user_key = self._user_session_key(user_id)
        old_sid = self.client.get(user_key)
        pipe = self.client.pipeline()
        if old_sid:
            pipe.delete(self._session_key(old_sid))
        pipe.set(user_key, sid, ex=ttl_seconds)
        pipe.set(self._session_key(sid), user_id, ex=ttl_seconds)
        pipe.set(
            self._refresh_token_key(refresh_jti),
            self._refresh_value("active", user_id, sid),
            ex=ttl_seconds,
        )
        pipe.execute()
        logger.info(
            "token session started user_id=%s sid=%s refresh_jti=%s ttl_seconds=%s replaced_sid=%s",
            user_id,
            _short_id(sid),
            _short_id(refresh_jti),
            ttl_seconds,
            _short_id(old_sid),
        )

    def is_session_active(self, *, user_id: str, sid: str) -> bool:
        current_sid, session_user = self.client.mget(
            [self._user_session_key(user_id), self._session_key(sid)]
        )
        is_active = current_sid == sid and session_user == user_id
        if not is_active:
            logger.debug(
                "token session inactive user_id=%s sid=%s current_sid=%s session_user=%s",
                user_id,
                _short_id(sid),
                _short_id(current_sid),
                session_user,
            )
        return is_active

    def rotate_refresh_token(
        self,
        *,
        user_id: str,
        sid: str,
        old_jti: str,
        new_jti: str,
        ttl_seconds: int,
    ) -> None:
        result = self.client.eval(
            self._ROTATE_SCRIPT,
            4,
            self._user_session_key(user_id),
            self._session_key(sid),
            self._refresh_token_key(old_jti),
            self._refresh_token_key(new_jti),
            user_id,
            sid,
            self._refresh_value("active", user_id, sid),
            self._refresh_value("used", user_id, sid),
            ttl_seconds,
        )
        if result == "replay":
            logger.warning(
                "refresh token replay detected user_id=%s sid=%s old_jti=%s",
                user_id,
                _short_id(sid),
                _short_id(old_jti),
            )
            raise RefreshTokenReplayError()
        if result != "ok":
            logger.warning(
                "refresh token rotation rejected user_id=%s sid=%s old_jti=%s result=%s",
                user_id,
                _short_id(sid),
                _short_id(old_jti),
                result,
            )
            raise RefreshTokenInvalidError()
        logger.info(
            "refresh token rotated user_id=%s sid=%s old_jti=%s new_jti=%s ttl_seconds=%s",
            user_id,
            _short_id(sid),
            _short_id(old_jti),
            _short_id(new_jti),
            ttl_seconds,
        )

    def revoke_session(self, *, user_id: str, sid: str) -> None:
        self.client.eval(
            self._REVOKE_SCRIPT,
            2,
            self._user_session_key(user_id),
            self._session_key(sid),
            sid,
        )
        logger.info("token session revoked user_id=%s sid=%s", user_id, _short_id(sid))

    def revoke_user_session(self, *, user_id: str) -> None:
        self.client.eval(
            self._REVOKE_USER_SCRIPT,
            1,
            self._user_session_key(user_id),
            self._key("session:"),
        )
        logger.info("user token session revoked user_id=%s", user_id)

    def _key(self, name: str) -> str:
        return f"{self.key_prefix}:auth:{name}"

    def _user_session_key(self, user_id: str) -> str:
        return self._key(f"user_session:{user_id}")

    def _session_key(self, sid: str) -> str:
        return self._key(f"session:{sid}")

    def _refresh_token_key(self, jti: str) -> str:
        return self._key(f"rt:{jti}")

    @staticmethod
    def _refresh_value(status: str, user_id: str, sid: str) -> str:
        return f"{status}:{user_id}:{sid}"


class MemoryTokenSessionStore:
    def __init__(self, key_prefix: str) -> None:
        self.key_prefix = key_prefix
        self._items: dict[str, tuple[str, float]] = {}
        self._lock = RLock()
        logger.info("memory token session store initialized key_prefix=%s", key_prefix)

    def start_session(
        self,
        *,
        user_id: str,
        sid: str,
        refresh_jti: str,
        ttl_seconds: int,
    ) -> None:
        with self._lock:
            old_sid = self._get(self._user_session_key(user_id))
            if old_sid:
                self._delete(self._session_key(old_sid))
            self._set(self._user_session_key(user_id), sid, ttl_seconds)
            self._set(self._session_key(sid), user_id, ttl_seconds)
            self._set(
                self._refresh_token_key(refresh_jti),
                self._refresh_value("active", user_id, sid),
                ttl_seconds,
            )
            logger.info(
                "token session started user_id=%s sid=%s refresh_jti=%s ttl_seconds=%s replaced_sid=%s",
                user_id,
                _short_id(sid),
                _short_id(refresh_jti),
                ttl_seconds,
                _short_id(old_sid),
            )

    def is_session_active(self, *, user_id: str, sid: str) -> bool:
        with self._lock:
            current_sid = self._get(self._user_session_key(user_id))
            session_user = self._get(self._session_key(sid))
            is_active = current_sid == sid and session_user == user_id
            if not is_active:
                logger.debug(
                    "token session inactive user_id=%s sid=%s current_sid=%s session_user=%s",
                    user_id,
                    _short_id(sid),
                    _short_id(current_sid),
                    session_user,
                )
            return is_active

    def rotate_refresh_token(
        self,
        *,
        user_id: str,
        sid: str,
        old_jti: str,
        new_jti: str,
        ttl_seconds: int,
    ) -> None:
        with self._lock:
            if not self.is_session_active(user_id=user_id, sid=sid):
                logger.warning(
                    "refresh token rotation rejected user_id=%s sid=%s old_jti=%s result=invalid_session",
                    user_id,
                    _short_id(sid),
                    _short_id(old_jti),
                )
                raise RefreshTokenInvalidError()

            old_key = self._refresh_token_key(old_jti)
            old_value = self._get(old_key)
            used_value = self._refresh_value("used", user_id, sid)
            if old_value == used_value:
                logger.warning(
                    "refresh token replay detected user_id=%s sid=%s old_jti=%s",
                    user_id,
                    _short_id(sid),
                    _short_id(old_jti),
                )
                self.revoke_session(user_id=user_id, sid=sid)
                raise RefreshTokenReplayError()

            active_value = self._refresh_value("active", user_id, sid)
            if old_value != active_value:
                logger.warning(
                    "refresh token rotation rejected user_id=%s sid=%s old_jti=%s result=invalid_token",
                    user_id,
                    _short_id(sid),
                    _short_id(old_jti),
                )
                raise RefreshTokenInvalidError()

            self._set(old_key, used_value, ttl_seconds)
            self._set(self._refresh_token_key(new_jti), active_value, ttl_seconds)
            self._set(self._user_session_key(user_id), sid, ttl_seconds)
            self._set(self._session_key(sid), user_id, ttl_seconds)
            logger.info(
                "refresh token rotated user_id=%s sid=%s old_jti=%s new_jti=%s ttl_seconds=%s",
                user_id,
                _short_id(sid),
                _short_id(old_jti),
                _short_id(new_jti),
                ttl_seconds,
            )

    def revoke_session(self, *, user_id: str, sid: str) -> None:
        with self._lock:
            if self._get(self._user_session_key(user_id)) == sid:
                self._delete(self._user_session_key(user_id))
            self._delete(self._session_key(sid))
            logger.info(
                "token session revoked user_id=%s sid=%s",
                user_id,
                _short_id(sid),
            )

    def revoke_user_session(self, *, user_id: str) -> None:
        with self._lock:
            sid = self._get(self._user_session_key(user_id))
            if sid:
                self._delete(self._session_key(sid))
                self._delete(self._user_session_key(user_id))
            logger.info(
                "user token session revoked user_id=%s sid=%s",
                user_id,
                _short_id(sid),
            )

    def clear(self) -> None:
        with self._lock:
            self._items.clear()
            logger.debug("memory token session store cleared")

    def _set(self, key: str, value: str, ttl_seconds: int) -> None:
        self._items[key] = (value, time.monotonic() + ttl_seconds)

    def _get(self, key: str) -> str | None:
        item = self._items.get(key)
        if item is None:
            return None
        value, expires_at = item
        if expires_at <= time.monotonic():
            self._delete(key)
            return None
        return value

    def _delete(self, key: str) -> None:
        self._items.pop(key, None)

    def _key(self, name: str) -> str:
        return f"{self.key_prefix}:auth:{name}"

    def _user_session_key(self, user_id: str) -> str:
        return self._key(f"user_session:{user_id}")

    def _session_key(self, sid: str) -> str:
        return self._key(f"session:{sid}")

    def _refresh_token_key(self, jti: str) -> str:
        return self._key(f"rt:{jti}")

    @staticmethod
    def _refresh_value(status: str, user_id: str, sid: str) -> str:
        return f"{status}:{user_id}:{sid}"


@lru_cache
def get_token_session_store() -> TokenSessionStore:
    if settings.redis_url == "memory://":
        return MemoryTokenSessionStore(settings.redis_key_prefix)
    return RedisTokenSessionStore(settings.redis_url, settings.redis_key_prefix)
