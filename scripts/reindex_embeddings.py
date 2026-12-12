"""Recrea la columna de vectores y recalcula los embeddings de la base de conocimiento.

Uso:
    VECTOR_DIM=768 EMBEDDINGS_BACKEND=ollama python scripts/reindex_embeddings.py --recreate
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import rag  # noqa: E402
from app.config import settings  # noqa: E402
from app.db import SessionLocal, engine, init_db  # noqa: E402
from app.embeddings import embeddings  # noqa: E402
from app.migrations import ensure_schema  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="Recalcula los embeddings de la base de conocimiento")
    parser.add_argument("--dimension", type=int, default=settings.vector_dim,
                        help="dimensión de los vectores (VECTOR_DIM)")
    parser.add_argument("--recreate", action="store_true",
                        help="recrea la columna si la dimensión cambia (requiere PostgreSQL)")
    args = parser.parse_args()

    settings.vector_dim = args.dimension
    init_db()
    summary = ensure_schema(engine, recreate_vector=args.recreate)
    if summary["aplicado"]:
        print("migraciones aplicadas:", summary["aplicado"])
    else:
        print("no hizo falta ninguna migración")

    with SessionLocal() as db:
        rag.rebuild_index(db)
        total = len(rag.retrieve(db, "prueba", k=100))
    print(f"embeddings recalculados con el motor '{embeddings.backend_name()}' "
          f"({embeddings.dimension} dimensiones); {total} documentos indexados")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
