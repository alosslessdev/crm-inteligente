"""Configura una base SQLite temporal y un motor sin modelo ANTES de importar la aplicación."""
import os
import tempfile

_TMP = tempfile.mkdtemp(prefix="crm-tests-")
os.environ["CRM_DB_PATH"] = os.path.join(_TMP, "test.db")
os.environ["SECRET_KEY"] = "test-secret"
os.environ["JEV_ENGINE"] = "heuristico"
os.environ["OPENCODE_WORKDIR"] = os.path.join(_TMP, "opencode")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as test_client:
        yield test_client
