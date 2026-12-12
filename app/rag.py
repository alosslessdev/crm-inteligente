"""Recuperación aumentada (RAG) sobre la base de conocimiento.

Los embeddings los produce `app/embeddings.py` (Ollama, API compatible con OpenAI o el respaldo
determinista con hashing). El almacenamiento y la búsqueda usan **pgvector** en PostgreSQL
(distancia coseno con índice ivfflat) y coseno en Python sobre JSON en SQLite.
"""
from __future__ import annotations

import logging

from sqlalchemy import text
from sqlalchemy.orm import Session

from .config import settings
from .db import KnowledgeDoc, Vector
from .embeddings import EmbeddingsError, embeddings

logger = logging.getLogger(__name__)


def cosine(left: list[float], right: list[float]) -> float:
    if not left or not right:
        return 0.0
    return round(sum(a * b for a, b in zip(left, right)), 4)


def using_pgvector(db: Session) -> bool:
    bind = db.get_bind()
    return bind.dialect.name == "postgresql" and Vector is not None


def _vector_literal(vector: list[float]) -> str:
    return "[" + ",".join(f"{value:.8f}" for value in vector) + "]"


def _documents_text(documents: list[KnowledgeDoc]) -> list[str]:
    return [f"{document.title} {document.content}" for document in documents]


def rebuild_index(db: Session) -> None:
    """Recalcula los embeddings de la base de conocimiento con el motor configurado."""
    documents = db.query(KnowledgeDoc).all()
    texts = _documents_text(documents)
    embeddings.fit(texts)
    vectors = embeddings.embed(texts) if texts else []
    if vectors and len(vectors[0]) != settings.vector_dim:
        raise EmbeddingsError(
            f"el motor de embeddings devuelve {len(vectors[0])} dimensiones y la columna es "
            f"vector({settings.vector_dim}). Ejecuta scripts/reindex_embeddings.py --recreate "
            f"--dimension {len(vectors[0])} para recrear la columna y recalcular."
        )
    for document, vector in zip(documents, vectors):
        document.embedding = vector
    db.commit()


def retrieve(db: Session, query: str, k: int = 3) -> list[tuple[KnowledgeDoc, float]]:
    documents = db.query(KnowledgeDoc).all()
    if not documents:
        return []
    if any(document.embedding is None or len(document.embedding) == 0 for document in documents):
        rebuild_index(db)
        documents = db.query(KnowledgeDoc).all()
    if embeddings.backend == "hash" and not embeddings.idf:
        embeddings.fit(_documents_text(documents))

    try:
        query_vector = embeddings.embed_one(query)
    except Exception as exc:  # el proveedor de embeddings no está disponible
        logger.warning("no se pudo vectorizar la consulta (%s); el RAG queda sin respuesta", exc)
        return []

    if using_pgvector(db):
        rows = db.execute(
            text(
                "SELECT id, 1 - (embedding <=> CAST(:qv AS vector)) AS score "
                "FROM knowledge_docs ORDER BY embedding <=> CAST(:qv AS vector) LIMIT :k"
            ),
            {"qv": _vector_literal(query_vector), "k": k},
        ).all()
        by_id = {document.id: document for document in documents}
        return [(by_id[row.id], round(float(row.score), 4)) for row in rows if row.id in by_id]

    scored = [(document, cosine(query_vector, list(document.embedding or []))) for document in documents]
    scored.sort(key=lambda item: item[1], reverse=True)
    return scored[:k]


def best_context(db: Session, query: str, category: str | None = None) -> tuple[str | None, float, KnowledgeDoc | None]:
    results = retrieve(db, query, k=5)
    if category:
        results.sort(key=lambda item: (item[1] if item[0].category == category else 0.0), reverse=True)
    for document, score in results:
        if score >= settings.rag_min_score:
            return document.content, score, document
    return None, results[0][1] if results else 0.0, None


def add_document(db: Session, title: str, content: str, category: str, source: str) -> KnowledgeDoc:
    document = KnowledgeDoc(title=title, content=content, category=category, source=source)
    db.add(document)
    db.commit()
    rebuild_index(db)
    return db.get(KnowledgeDoc, document.id)
