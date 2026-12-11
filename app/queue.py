"""Cola de trabajos en Redis para procesar los mensajes entrantes fuera del proceso de API."""
from __future__ import annotations

import json
import logging

from .config import settings

logger = logging.getLogger(__name__)
JOB_KEY = "crm:jobs"
FAILED_KEY = "crm:jobs:failed"


class JobQueue:
    def __init__(self) -> None:
        self.client = None

    def connect(self) -> bool:
        if settings.queue_backend != "redis":
            return False
        try:
            import redis

            # socket_timeout=None: BRPOP bloquea hasta su propio timeout. redis-py usa 5 s por
            # defecto y abortaría la espera con TimeoutError antes de que BRPOP devuelva.
            self.client = redis.Redis.from_url(
                settings.redis_url, decode_responses=True,
                socket_timeout=None, socket_connect_timeout=5,
                socket_keepalive=True, health_check_interval=30,
            )
            self.client.ping()
            return True
        except Exception as exc:
            logger.warning("Redis no disponible para colas: %s", exc)
            self.client = None
            return False

    @property
    def enabled(self) -> bool:
        return self.client is not None

    def enqueue(self, job: dict) -> None:
        if self.client is None:
            raise RuntimeError("cola de Redis no disponible")
        self.client.lpush(JOB_KEY, json.dumps(job))

    def dequeue(self, timeout: int = 5) -> dict | None:
        if self.client is None:
            return None
        try:
            item = self.client.brpop(JOB_KEY, timeout=max(1, timeout))
        except Exception as exc:  # timeout de socket o conexión caída: se reconecta
            logger.warning("error al leer la cola: %s", exc)
            self.client = None
            return None
        if item is None:
            return None
        _, raw = item
        return json.loads(raw)

    def fail(self, job: dict) -> None:
        if self.client is not None:
            self.client.rpush(FAILED_KEY, json.dumps(job))

    def stats(self) -> dict:
        if self.client is None:
            return {"backend": "sync", "pendientes": 0, "fallidos": 0}
        return {
            "backend": "redis",
            "pendientes": int(self.client.llen(JOB_KEY)),
            "fallidos": int(self.client.llen(FAILED_KEY)),
        }

    def clear(self) -> None:
        if self.client is not None:
            self.client.delete(JOB_KEY, FAILED_KEY)


queue = JobQueue()
