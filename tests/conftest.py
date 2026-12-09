"""Configura una base SQLite temporal ANTES de importar la aplicación."""
import os
import tempfile

os.environ["CRM_DB_PATH"] = os.path.join(tempfile.mkdtemp(prefix="crm-tests-"), "test.db")
os.environ["SECRET_KEY"] = "test-secret"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as test_client:
        yield test_client
