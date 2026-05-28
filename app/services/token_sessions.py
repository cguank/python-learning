from __future__ import annotations

from functools import lru_cache
from threading import RLock
import time
from typing import Protocol

from app.core.config import settings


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


class  RedisTokenSessionStore:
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

    def is_session_active(self, *, user_id: str, sid: str) -> bool:
        current_sid, session_user = self.client.mget(
            [self._user_session_key(user_id), self._session_key(sid)]
        )
        return current_sid == sid and session_user == user_id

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
            raise RefreshTokenReplayError()
        if result != "ok":
            raise RefreshTokenInvalidError()

    def revoke_session(self, *, user_id: str, sid: str) -> None:
        self.client.eval(
            self._REVOKE_SCRIPT,
            2,
            self._user_session_key(user_id),
            self._session_key(sid),
            sid,
        )

    def revoke_user_session(self, *, user_id: str) -> None:
        self.client.eval(
            self._REVOKE_USER_SCRIPT,
            1,
            self._user_session_key(user_id),
            self._key("session:"),
        )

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

    def is_session_active(self, *, user_id: str, sid: str) -> bool:
        with self._lock:
            current_sid = self._get(self._user_session_key(user_id))
            session_user = self._get(self._session_key(sid))
            return current_sid == sid and session_user == user_id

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
                raise RefreshTokenInvalidError()

            old_key = self._refresh_token_key(old_jti)
            old_value = self._get(old_key)
            used_value = self._refresh_value("used", user_id, sid)
            if old_value == used_value:
                self.revoke_session(user_id=user_id, sid=sid)
                raise RefreshTokenReplayError()

            active_value = self._refresh_value("active", user_id, sid)
            if old_value != active_value:
                raise RefreshTokenInvalidError()

            self._set(old_key, used_value, ttl_seconds)
            self._set(self._refresh_token_key(new_jti), active_value, ttl_seconds)
            self._set(self._user_session_key(user_id), sid, ttl_seconds)
            self._set(self._session_key(sid), user_id, ttl_seconds)

    def revoke_session(self, *, user_id: str, sid: str) -> None:
        with self._lock:
            if self._get(self._user_session_key(user_id)) == sid:
                self._delete(self._user_session_key(user_id))
            self._delete(self._session_key(sid))

    def revoke_user_session(self, *, user_id: str) -> None:
        with self._lock:
            sid = self._get(self._user_session_key(user_id))
            if sid:
                self._delete(self._session_key(sid))
                self._delete(self._user_session_key(user_id))

    def clear(self) -> None:
        with self._lock:
            self._items.clear()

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
