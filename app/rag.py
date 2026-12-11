"""Recuperación aumentada (RAG) sobre la base de conocimiento.

Embeddings deterministas: TF-IDF disperso con hashing (256 dimensiones por defecto), sin
depender de un modelo de embeddings externo. El almacenamiento y la búsqueda usan **pgvector**
en PostgreSQL (distancia coseno con índice ivfflat) y JSON + coseno en Python en SQLite.
"""
from __future__ import annotations

import hashlib
import math
import re
from collections import Counter

from sqlalchemy import text
from sqlalchemy.orm import Session

from .config import settings
from .db import KnowledgeDoc, Vector
from .jev import normalize

DIM = settings.vector_dim
TOKEN_RE = re.compile(r"[a-z0-9áéíóúñ]+")


def tokens(text_value: str) -> list[str]:
    return TOKEN_RE.findall(normalize(text_value))


def vectorize(text_value: str, idf: dict[str, float]) -> list[float]:
    counts = Counter(tokens(text_value))
    vector = [0.0] * DIM
    for token, count in counts.items():
        digest = hashlib.sha1(token.encode()).digest()
        bucket = int.from_bytes(digest[:2], "big") % DIM
        sign = 1.0 if digest[2] % 2 == 0 else -1.0
        vector[bucket] += sign * (1.0 + math.log(count)) * idf.get(token, 1.0)
    norm = math.sqrt(sum(value * value for value in vector))
    return [value / norm for value in vector] if norm else vector


def build_idf(documents: list[KnowledgeDoc]) -> dict[str, float]:
    total = len(documents)
    frequency: Counter[str] = Counter()
    for document in documents:
        frequency.update(set(tokens(document.title + " " + document.content)))
    return {token: math.log((1 + total) / (1 + count)) + 1.0 for token, count in frequency.items()}


def rebuild_index(db: Session) -> None:
    documents = db.query(KnowledgeDoc).all()
    idf = build_idf(documents)
    for document in documents:
        document.embedding = vectorize(document.title + " " + document.content, idf)
    db.commit()


def cosine(left: list[float], right: list[float]) -> float:
    if not left or not right:
        return 0.0
    return round(sum(a * b for a, b in zip(left, right)), 4)


def using_pgvector(db: Session) -> bool:
    bind = db.get_bind()
    return bind.dialect.name == "postgresql" and Vector is not None


def _vector_literal(vector: list[float]) -> str:
    return "[" + ",".join(f"{value:.8f}" for value in vector) + "]"


def retrieve(db: Session, query: str, k: int = 3) -> list[tuple[KnowledgeDoc, float]]:
    documents = db.query(KnowledgeDoc).all()
    if not documents:
        return []
    if any(document.embedding is None or len(document.embedding) == 0 for document in documents):
        rebuild_index(db)
        documents = db.query(KnowledgeDoc).all()
    idf = build_idf(documents)
    query_vector = vectorize(query, idf)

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
