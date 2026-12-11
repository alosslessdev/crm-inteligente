"""Recuperación aumentada (RAG) sobre la base de conocimiento.

Implementación local determinista: TF-IDF disperso con hashing (256 dimensiones).
No requiere servicios externos; en producción se sustituye por pgvector manteniendo
la misma interfaz `retrieve(db, query, k)`.
"""
from __future__ import annotations

import hashlib
import math
import re
from collections import Counter

from sqlalchemy.orm import Session

from .config import settings
from .db import KnowledgeDoc
from .jev import normalize

DIM = 256
TOKEN_RE = re.compile(r"[a-z0-9áéíóúñ]+")


def tokens(text: str) -> list[str]:
    return TOKEN_RE.findall(normalize(text))


def vectorize(text: str, idf: dict[str, float]) -> list[float]:
    counts = Counter(tokens(text))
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


def retrieve(db: Session, query: str, k: int = 3) -> list[tuple[KnowledgeDoc, float]]:
    documents = db.query(KnowledgeDoc).all()
    if not documents:
        return []
    if not documents[0].embedding:
        rebuild_index(db)
        documents = db.query(KnowledgeDoc).all()
    idf = build_idf(documents)
    query_vector = vectorize(query, idf)
    scored = [(document, cosine(query_vector, document.embedding)) for document in documents]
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
