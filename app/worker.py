"""Worker de cola: consume mensajes entrantes de Redis y ejecuta el pipeline del CRM."""
from __future__ import annotations

import asyncio
import logging
import sys
import time

from . import bootstrap
from .config import settings
from .db import Contact, Conversation, SessionLocal, init_db
from .events import bus
from .orchestrator import process_inbound
from .queue import queue

logger = logging.getLogger(__name__)


async def _process(job: dict) -> dict:
    with SessionLocal() as db:
        contact = db.get(Contact, job["contact_id"])
        conversation = db.get(Conversation, job["conversation_id"])
        if contact is None or conversation is None:
            raise ValueError("contacto o conversación inexistente")
        return await process_inbound(db, contact, job["text"], job["channel"],
                                     job.get("external_id"), conversation,
                                     provider_message_id=job.get("provider_message_id", ""),
                                     thread_id=job.get("thread_id", ""),
                                     subject=job.get("subject", ""))


def process_job(job: dict) -> dict:
    return asyncio.run(_process(job))


def run_once(timeout: int = 5) -> dict | None:
    """Procesa un trabajo de la cola. Devuelve el resultado, o None si no había trabajo."""
    job = queue.dequeue(timeout=timeout)
    if job is None:
        return None
    attempts = int(job.get("attempts", 0)) + 1
    try:
        result = process_job(job)
        logger.info("trabajo procesado: conversación %s", result.get("conversation_id"))
        return result
    except Exception as exc:
        logger.exception("fallo al procesar el trabajo")
        job["attempts"] = attempts
        job["error"] = str(exc)[:300]
        if attempts >= settings.worker_max_attempts:
            queue.fail(job)
        else:
            queue.enqueue(job)
        return None


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    bootstrap.initialize_app()
    if not queue.connect() or not bus.connect():
        logger.error("Redis no disponible: el worker no puede iniciar")
        sys.exit(1)
    logger.info("worker en espera de trabajos en %s", settings.redis_url)
    failures = 0
    while True:
        if not queue.enabled and not queue.connect():
            failures += 1
            logger.error("Redis no disponible (intento %s)", failures)
            if failures >= 5:
                sys.exit(1)
            time.sleep(3)
            continue
        try:
            run_once()
            failures = 0
        except Exception:
            logger.exception("error inesperado en el worker")
            failures += 1
            if failures >= 5:
                sys.exit(1)
            time.sleep(2)


if __name__ == "__main__":
    main()
