"""Arranque de la aplicación: esquema, embeddings alineados y datos de demostración."""
from __future__ import annotations

import logging

from . import rag
from .config import settings
from .db import SessionLocal, engine, init_db
from .embeddings import embeddings
from .migrations import ensure_schema
from .seed import seed_if_empty

logger = logging.getLogger(__name__)


def align_embeddings() -> dict:
    """Alinea la columna de vectores con el modelo de embeddings y recalcula los vectores.

    Si el motor real devuelve una dimensión distinta a la de la columna (por ejemplo, al pasar
    de 256 dimensiones del respaldo con hashing a 768 de un modelo), la columna se recrea y los
    embeddings se vuelven a calcular.
    """
    target = embeddings.probe_dimension()
    if target != settings.vector_dim:
        logger.info("dimensión de embeddings: %s (la columna era %s)", target, settings.vector_dim)
        settings.vector_dim = target
    summary = ensure_schema(engine, recreate_vector=True, target_dim=target)
    if summary["aplicado"]:
        try:
            with SessionLocal() as db:
                rag.rebuild_index(db)
        except Exception as exc:  # el CRM sigue funcionando; el RAG avisará en los logs
            logger.error("no se pudieron recalcular los embeddings: %s", exc)
    return summary


def initialize_app() -> dict:
    init_db()
    applied = align_embeddings()
    seeded = seed_if_empty()
    return {"migraciones": applied["aplicado"], "sembrado": seeded,
            "embeddings": embeddings.backend_name(), "dimension": embeddings.dimension}
