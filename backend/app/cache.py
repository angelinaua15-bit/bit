import json

import redis.asyncio as redis

from .config import get_settings

_client: redis.Redis | None = None


def get_redis() -> redis.Redis:
    global _client
    if _client is None:
        _client = redis.from_url(get_settings().redis_url, decode_responses=True, socket_connect_timeout=3)
    return _client


async def cached(key: str, ttl: int, producer):
    """Кеш у Redis. Якщо Redis недоступний, дані просто читаються з джерела."""
    r = get_redis()
    try:
        if (hit := await r.get(key)) is not None:
            return json.loads(hit)
    except redis.RedisError:
        return await producer()
    value = await producer()
    try:
        await r.set(key, json.dumps(value), ex=ttl)
    except redis.RedisError:
        pass
    return value


async def hit_limit(key: str, limit: int, window: int) -> bool:
    r = get_redis()
    n = await r.incr(f"rl:{key}")
    if n == 1:
        await r.expire(f"rl:{key}", window)
    return n > limit
