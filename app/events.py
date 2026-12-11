"""Bus de eventos: Redis pub/sub entre procesos con respaldo local en memoria.

El worker publica las respuestas en `crm:events:{conversation_id}`; cada proceso de API
suscrito reenvía el evento a sus WebSocket locales. Sin Redis se usa `ConnectionManager`.
"""
from __future__ import annotations

import asyncio
import json
import logging

from .config import settings
from .realtime import manager

logger = logging.getLogger(__name__)
CHANNEL_PREFIX = "crm:events:"


class EventBus:
    def __init__(self) -> None:
        self.client = None  # redis.Redis síncrono para publicar
        self._subscriber_task: asyncio.Task | None = None

    def connect(self) -> bool:
        if settings.queue_backend != "redis":
            return False
        try:
            import redis

            self.client = redis.Redis.from_url(settings.redis_url, decode_responses=True)
            self.client.ping()
            return True
        except Exception as exc:  # Redis caído o librería ausente
            logger.warning("Redis no disponible para eventos: %s", exc)
            self.client = None
            return False

    @property
    def enabled(self) -> bool:
        return self.client is not None

    async def publish(self, conversation_id: int, payload: dict) -> None:
        if self.client is not None:
            try:
                self.client.publish(f"{CHANNEL_PREFIX}{conversation_id}", json.dumps(payload))
                return
            except Exception as exc:
                logger.warning("fallo al publicar en Redis: %s", exc)
        await manager.publish(conversation_id, payload)

    async def _subscribe(self) -> None:
        import redis.asyncio as aioredis

        client = aioredis.from_url(settings.redis_url, decode_responses=True)
        pubsub = client.pubsub()
        await pubsub.psubscribe(f"{CHANNEL_PREFIX}*")
        try:
            async for message in pubsub.listen():
                if message.get("type") != "pmessage":
                    continue
                channel = str(message.get("channel", ""))
                try:
                    conversation_id = int(channel.rsplit(":", 1)[-1])
                    payload = json.loads(message["data"])
                except (ValueError, TypeError, json.JSONDecodeError):
                    continue
                await manager.publish(conversation_id, payload)
        finally:
            await pubsub.aclose()
            await client.aclose()

    def start_subscriber(self) -> None:
        if self.client is None or self._subscriber_task is not None:
            return
        self._subscriber_task = asyncio.create_task(self._subscribe())

    async def stop_subscriber(self) -> None:
        if self._subscriber_task is not None:
            self._subscriber_task.cancel()
            self._subscriber_task = None


bus = EventBus()
