"""Migraciones incrementales de esquema.

`Base.metadata.create_all()` no altera tablas que ya existen, así que los cambios de columna
(columnas nuevas en `messages`, cambio de dimensión del vector de conocimiento) se aplican aquí.
"""
from __future__ import annotations

import logging

from sqlalchemy import inspect, text
from sqlalchemy.engine import Engine

logger = logging.getLogger(__name__)

MESSAGE_COLUMNS = {
    "provider_message_id": "TEXT",
    "thread_id": "TEXT",
    "subject": "TEXT",
}


def ensure_schema(engine: Engine, recreate_vector: bool = False,
                  target_dim: int | None = None) -> dict:
    """Aplica los cambios de esquema pendientes. Devuelve un resumen de lo aplicado."""
    applied: list[str] = []
    inspector = inspect(engine)
    tables = set(inspector.get_table_names())

    if "messages" in tables:
        existing = {column["name"] for column in inspector.get_columns("messages")}
        for column, sql_type in MESSAGE_COLUMNS.items():
            if column not in existing:
                _add_column(engine, "messages", column, sql_type)
                applied.append(f"messages.{column}")

    if "knowledge_docs" in tables:
        if engine.dialect.name == "postgresql":
            applied.extend(_ensure_vector_column(engine, recreate_vector, target_dim))
            _create_vector_index(engine)
        else:
            existing = {column["name"] for column in inspector.get_columns("knowledge_docs")}
            if "embedding" not in existing:
                _add_column(engine, "knowledge_docs", "embedding", "JSON")
                applied.append("knowledge_docs.embedding")

    return {"aplicado": applied}


def _add_column(engine: Engine, table: str, column: str, sql_type: str) -> None:
    if engine.dialect.name == "postgresql":
        statement = f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS {column} {sql_type}"
    else:
        statement = f"ALTER TABLE {table} ADD COLUMN {column} {sql_type}"
    with engine.begin() as connection:
        connection.execute(text(statement))
    logger.info("columna añadida: %s.%s", table, column)


def _vector_dimension(engine: Engine) -> int | None:
    with engine.begin() as connection:
        row = connection.execute(text(
            "SELECT format_type(a.atttypid, a.atttypmod) AS tipo "
            "FROM pg_attribute a JOIN pg_class c ON c.oid = a.attrelid "
            "JOIN pg_namespace n ON n.oid = c.relnamespace "
            "WHERE c.relname = 'knowledge_docs' AND a.attname = 'embedding' AND n.nspname = 'public'"
        )).first()
    if row is None or row.tipo is None:
        return None
    digits = "".join(character for character in row.tipo if character.isdigit())
    return int(digits) if digits else None


def _ensure_vector_column(engine: Engine, recreate: bool, target_dim: int | None = None) -> list[str]:
    from .config import settings

    applied: list[str] = []
    current = _vector_dimension(engine)
    target = target_dim or settings.vector_dim
    if current is None:
        return applied
    if current == target:
        _create_vector_index(engine)
        return applied
    if not recreate:
        logger.warning(
            "knowledge_docs.embedding es vector(%s) y VECTOR_DIM=%s; ejecuta "
            "scripts/reindex_embeddings.py para recrear la columna", current, target)
        return applied
    with engine.begin() as connection:
        connection.execute(text("DROP INDEX IF EXISTS knowledge_docs_embedding_idx"))
        connection.execute(text("ALTER TABLE knowledge_docs DROP COLUMN embedding"))
        connection.execute(text(f"ALTER TABLE knowledge_docs ADD COLUMN embedding vector({target})"))
    _create_vector_index(engine)
    applied.append(f"knowledge_docs.embedding:vector({current})->vector({target})")
    logger.info("columna de vectores recreada: vector(%s)", target)
    return applied


def _create_vector_index(engine: Engine) -> None:
    with engine.begin() as connection:
        connection.execute(text(
            "CREATE INDEX IF NOT EXISTS knowledge_docs_embedding_idx "
            "ON knowledge_docs USING ivfflat (embedding vector_cosine_ops) WITH (lists = 100)"
        ))
