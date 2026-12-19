from __future__ import annotations

import json
import logging
from contextlib import contextmanager
from typing import Iterator, Optional

try:
    import redis
    from redis.exceptions import LockError, RedisError
except Exception:  # pragma: no cover - optional runtime dependency fallback
    redis = None  # type: ignore[assignment]
    LockError = Exception  # type: ignore[assignment,misc]
    RedisError = Exception  # type: ignore[assignment,misc]

log = logging.getLogger("vfl.redis")


class _LocalCooldownFallback:
    """Minimal fallback matching Cooldown.allow() when Redis is unavailable."""

    def __init__(self, minutes: int = 60) -> None:
        self.minutes = int(minutes)
        self._last: dict[tuple[str, str], int] = {}

    def allow(self, key: str, reason: str, sim_minute: int) -> bool:
        pair = (key, reason)
        last = self._last.get(pair)
        if last is not None and last <= sim_minute < last + self.minutes:
            return False
        self._last[pair] = sim_minute
        return True


class RedisCoordinator:
    """Optional Redis layer for distributed farm locks, sync caching, Pub/Sub, and worker cooldowns."""

    def __init__(self, redis_url: str, key_prefix: str = "vfl") -> None:
        self.redis_url = str(redis_url or "").strip()
        self.prefix = str(key_prefix or "vfl").strip(":")
        self._client = None
        self.enabled = False

        if not self.redis_url or redis is None:
            return

        try:
            client = redis.Redis.from_url(
                self.redis_url,
                decode_responses=True,
                socket_connect_timeout=2.0,
                socket_timeout=2.0,
            )
            client.ping()
            self._client = client
            self.enabled = True
        except Exception as exc:
            log.warning("Redis unavailable (%s); continuing without distributed cache/lock.", exc)
            self._client = None
            self.enabled = False

    def _meta_key(self, farm_id: str) -> str:
        return f"{self.prefix}:meta:{farm_id}"

    def _perm_key(self, farm_id: str, user_id: int) -> str:
        return f"{self.prefix}:perm:{farm_id}:{int(user_id)}"

    def _lock_key(self, farm_id: str) -> str:
        return f"{self.prefix}:lock:farm:{farm_id}"

    def _event_channel(self, farm_id: str) -> str:
        return f"{self.prefix}:events:{farm_id}"

    def _cooldown_key(self, scope_key: str) -> str:
        return f"{self.prefix}:cooldown:{scope_key}"

    @contextmanager
    def farm_lock(
        self,
        farm_id: str,
        timeout: float = 15.0,
        blocking_timeout: float = 10.0,
    ) -> Iterator[None]:
        """Acquire a cross-replica Redis lock for farm_id; degrades cleanly if Redis is disabled."""
        if not self.enabled or self._client is None:
            yield
            return

        lock = None
        acquired = False
        try:
            lock = self._client.lock(
                self._lock_key(farm_id),
                timeout=timeout,
                blocking_timeout=blocking_timeout,
            )
            acquired = bool(lock.acquire(blocking=True))
            if not acquired:
                raise TimeoutError(f"Timed out acquiring distributed Redis lock for farm '{farm_id}'.")
        except RedisError as exc:
            log.warning("Redis lock skipped for farm %s due to error: %s", farm_id, exc)
            lock = None
            acquired = False

        try:
            yield
        finally:
            if lock is not None and acquired:
                try:
                    lock.release()
                except (LockError, RedisError):
                    pass

    def get_sync_meta(self, farm_id: str) -> Optional[dict]:
        if not self.enabled or self._client is None:
            return None
        try:
            raw = self._client.get(self._meta_key(farm_id))
            return json.loads(raw) if raw else None
        except Exception:
            return None

    def set_sync_meta(self, farm_id: str, meta: dict, ttl_sec: int = 30) -> None:
        if not self.enabled or self._client is None:
            return
        try:
            payload = json.dumps(meta, separators=(",", ":"))
            self._client.set(self._meta_key(farm_id), payload, ex=max(1, int(ttl_sec)))
            self._client.publish(self._event_channel(farm_id), payload)
        except Exception:
            pass

    def get_permission_cache(self, farm_id: str, user_id: int) -> Optional[dict]:
        if not self.enabled or self._client is None:
            return None
        try:
            raw = self._client.get(self._perm_key(farm_id, user_id))
            return json.loads(raw) if raw else None
        except Exception:
            return None

    def set_permission_cache(
        self, farm_id: str, user_id: int, perm: dict, ttl_sec: int = 10
    ) -> None:
        if not self.enabled or self._client is None:
            return
        try:
            payload = json.dumps(perm, separators=(",", ":"))
            self._client.set(self._perm_key(farm_id, user_id), payload, ex=max(1, int(ttl_sec)))
        except Exception:
            pass

    def invalidate_farm(self, farm_id: str, user_id: Optional[int] = None) -> None:
        if not self.enabled or self._client is None:
            return
        try:
            keys = [self._meta_key(farm_id)]
            if user_id is not None:
                keys.append(self._perm_key(farm_id, user_id))
            else:
                pattern = f"{self.prefix}:perm:{farm_id}:*"
                keys.extend(list(self._client.scan_iter(match=pattern)))
            if keys:
                self._client.delete(*keys)
        except Exception:
            pass

    def allow_distributed_cooldown(self, scope_key: str, cooldown_sec: int) -> Optional[bool]:
        """Atomically claim cooldown window across workers; returns None when Redis is unavailable."""
        if not self.enabled or self._client is None:
            return None
        try:
            claimed = self._client.set(
                self._cooldown_key(scope_key),
                "1",
                nx=True,
                ex=max(1, int(cooldown_sec)),
            )
            return bool(claimed)
        except Exception:
            return None

    def close(self) -> None:
        if self._client is not None:
            try:
                self._client.close()
            except Exception:
                pass
        self._client = None
        self.enabled = False


class RedisCooldown:
    """Distributed cooldown gate backed by Redis SET NX EX with automatic local fallback."""

    def __init__(
        self,
        redis_coord: Optional[RedisCoordinator] = None,
        minutes: int = 60,
        cooldown_sec: Optional[int] = None,
    ) -> None:
        self.redis = redis_coord
        self.minutes = int(minutes)
        self.cooldown_sec = int(cooldown_sec) if cooldown_sec is not None else max(1, self.minutes * 60)
        self._local = _LocalCooldownFallback(minutes=self.minutes)

    def allow(
        self,
        zone_id: str,
        reason: str,
        sim_minute: int,
        farm_id: str = "default",
    ) -> bool:
        if self.redis is not None and self.redis.enabled:
            scope = f"{farm_id}:{zone_id}:{reason}"
            result = self.redis.allow_distributed_cooldown(scope, self.cooldown_sec)
            if result is not None:
                return result
        return self._local.allow(f"{farm_id}:{zone_id}", reason, sim_minute)
