"""Pruebas de integración contra PostgreSQL+pgvector y Redis reales.

Ejecución (con los servicios levantados):

    CRM_INFRA=1 \
    DATABASE_URL=postgresql+psycopg://postgres:crm@localhost:5432/crm_test \
    REDIS_URL=redis://localhost:6379/1 \
    QUEUE_BACKEND=redis \
    python -m pytest -q tests/test_infra.py
"""
from __future__ import annotations

import json
import os
import time

import pytest

pytestmark = pytest.mark.skipif(os.getenv("CRM_INFRA") != "1",
                                reason="requiere PostgreSQL+pgvector y Redis")

import redis  # noqa: E402
from sqlalchemy import text  # noqa: E402

from app import rag  # noqa: E402
from app.bootstrap import align_embeddings  # noqa: E402
from app.config import settings  # noqa: E402
from app.db import Base, Contact, Conversation, Message, SessionLocal, engine, init_db, uses_pgvector  # noqa: E402
from app.embeddings import embeddings  # noqa: E402
from app.events import bus  # noqa: E402
from app.queue import queue  # noqa: E402
from app.worker import run_once  # noqa: E402


@pytest.fixture(scope="module", autouse=True)
def infrastructure():
    Base.metadata.drop_all(engine)
    init_db()
    align_embeddings()
    queue.connect()
    bus.connect()
    queue.clear()
    yield
    queue.clear()


def test_pgvector_extension_index_and_column():
    assert uses_pgvector() is True
    with SessionLocal() as db:
        extension = db.execute(text("SELECT extname FROM pg_extension WHERE extname = 'vector'")).scalar()
        assert extension == "vector"
        column_type = db.execute(text(
            "SELECT udt_name FROM information_schema.columns "
            "WHERE table_name = 'knowledge_docs' AND column_name = 'embedding'")).scalar()
        assert column_type == "vector"
        dimension = db.execute(text(
            "SELECT format_type(a.atttypid, a.atttypmod) FROM pg_attribute a "
            "JOIN pg_class c ON c.oid = a.attrelid "
            "WHERE c.relname = 'knowledge_docs' AND a.attname = 'embedding'")).scalar()
        assert dimension == f"vector({embeddings.dimension})"
        index = db.execute(text(
            "SELECT indexname FROM pg_indexes WHERE tablename = 'knowledge_docs' "
            "AND indexname = 'knowledge_docs_embedding_idx'")).scalar()
        assert index == "knowledge_docs_embedding_idx"


def test_retrieval_uses_pgvector_similarity():
    with SessionLocal() as db:
        rag.add_document(db, "Planes y precios", "El plan Pro cuesta 79 dólares al mes.", "ventas", "test")
        rag.add_document(db, "Envíos", "La entrega estándar toma de 3 a 5 días hábiles.", "postventa", "test")
        rag.add_document(db, "Devoluciones", "Las devoluciones se aceptan dentro de 30 días.", "postventa", "test")
        assert rag.using_pgvector(db) is True

        results = rag.retrieve(db, "¿cuánto cuesta el plan Pro?", k=3)
        assert results
        best_document, best_score = results[0]
        assert best_document.title == "Planes y precios"
        assert 0.0 < best_score <= 1.0
        assert results[0][1] >= results[-1][1]

        content, score, document = rag.best_context(db, "política de devoluciones")
        assert document is not None and document.title == "Devoluciones"
        assert score >= settings.rag_min_score


def test_analytics_on_postgres():
    from app import analytics

    with SessionLocal() as db:
        summary = analytics.summary(db)
    assert len(summary["kpis"]) >= 6
    assert isinstance(summary["series"]["mensajes_diarios"], list)
    assert isinstance(summary["series"]["canales"], list)


def test_queue_roundtrip_and_event_publication():
    with SessionLocal() as db:
        contact = Contact(name="Cliente Cola", email="cola@example.com", channels=["web"])
        db.add(contact)
        db.flush()
        conversation = Conversation(contact_id=contact.id, channel="web", status="abierta")
        db.add(conversation)
        db.commit()
        conversation_id, contact_id = conversation.id, contact.id

    client = redis.Redis.from_url(settings.redis_url, decode_responses=True)
    pubsub = client.pubsub()
    pubsub.subscribe(f"crm:events:{conversation_id}")
    time.sleep(0.2)

    queue.enqueue({"conversation_id": conversation_id, "contact_id": contact_id,
                   "text": "Mi pedido PED-1042 aún no llega", "channel": "web"})
    assert queue.stats()["pendientes"] == 1

    result = run_once(timeout=5)
    assert result is not None
    assert result["conversation_id"] == conversation_id
    assert result["duplicate"] is False
    assert queue.stats()["pendientes"] == 0

    with SessionLocal() as db:
        stored = db.query(Message).filter(Message.conversation_id == conversation_id).all()
        assert any(m.direction == "entrante" for m in stored)
        assert any(m.direction == "saliente" for m in stored)

    events = []
    for _ in range(5):
        message = pubsub.get_message(timeout=2)
        if message and message["type"] == "message":
            events.append(json.loads(message["data"]))
    assert events, "el worker debe publicar la respuesta en Redis"
    assert any(event["reply"]["text"] for event in events)
    pubsub.close()


def test_worker_retries_then_marks_failed():
    queue.clear()
    queue.enqueue({"conversation_id": 999999, "contact_id": 999999,
                   "text": "hola", "channel": "web"})
    for _ in range(settings.worker_max_attempts):
        assert run_once(timeout=2) is None
    stats = queue.stats()
    assert stats["pendientes"] == 0
    assert stats["fallidos"] == 1
    queue.clear()
