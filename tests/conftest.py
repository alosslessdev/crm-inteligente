"""Configura una base SQLite temporal y un motor sin modelo ANTES de importar la aplicación.

Las pruebas de infraestructura (`tests/test_infra.py`) se ejecutan con `CRM_INFRA=1` y usan
PostgreSQL+pgvector y Redis reales; el resto corre aislado en SQLite y sin cola.
"""
import os
import tempfile

_TMP = tempfile.mkdtemp(prefix="crm-tests-")
os.environ["CRM_DB_PATH"] = os.path.join(_TMP, "test.db")
os.environ["SECRET_KEY"] = "test-secret"
os.environ["JEV_ENGINE"] = "heuristico"
os.environ["OPENCODE_WORKDIR"] = os.path.join(_TMP, "opencode")
for _var in ("GMAIL_CLIENT_ID", "GMAIL_CLIENT_SECRET", "GMAIL_REFRESH_TOKEN", "GMAIL_TOPIC",
             "GMAIL_TOKEN", "GMAIL_WATCH_LABELS"):
    os.environ.pop(_var, None)
if os.getenv("CRM_INFRA") != "1":
    os.environ["QUEUE_BACKEND"] = "sync"
    os.environ["EMBEDDINGS_BACKEND"] = "hash"
    os.environ.pop("DATABASE_URL", None)
    os.environ.pop("REDIS_URL", None)

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def _esquema_de_pruebas():
    """Crea el esquema en la base temporal: hay módulos que no usan el cliente HTTP."""
    from app.db import init_db

    init_db()


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as test_client:
        yield test_client
