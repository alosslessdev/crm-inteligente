"""Pruebas del proveedor de embeddings y de su integración con el RAG."""
from __future__ import annotations

import math

import httpx
import pytest

from app import rag
from app.config import settings
from app.db import KnowledgeDoc, SessionLocal
from app.embeddings import Embeddings, EmbeddingsError


class _Response:
    def __init__(self, payload: dict, status_code: int = 200) -> None:
        self._payload = payload
        self.status_code = status_code

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise httpx.HTTPError(f"HTTP {self.status_code}")

    def json(self) -> dict:
        return self._payload


def test_hash_backend_is_deterministic_and_normalized():
    provider = Embeddings()
    provider.backend = "hash"
    provider.fit(["el plan pro cuesta 79", "las devoluciones se aceptan en 30 dias"])
    first = provider.embed(["devoluciones", "devoluciones"])[0]
    second = provider.embed(["devoluciones", "devoluciones"])[0]
    assert first == second
    assert len(first) == settings.vector_dim
    assert math.isclose(math.sqrt(sum(value * value for value in first)), 1.0, rel_tol=1e-6)


def test_ollama_backend_uses_api_embed(monkeypatch):
    monkeypatch.setattr(settings, "embeddings_backend", "ollama")
    provider = Embeddings()
    provider.backend = "ollama"
    captured: dict = {}

    def fake_post(url: str, **kwargs):
        captured["url"] = url
        captured["json"] = kwargs.get("json")
        return _Response({"embeddings": [[0.1, 0.2, 0.3] for _ in kwargs.get("json", {}).get("input", [])]})

    monkeypatch.setattr(httpx, "post", fake_post)
    vectors = provider.embed(["hola", "adios"])
    assert vectors == [[0.1, 0.2, 0.3], [0.1, 0.2, 0.3]]
    assert captured["url"].endswith("/api/embed")
    assert captured["json"]["input"] == ["hola", "adios"]
    assert captured["json"]["model"]


def test_openai_backend_uses_embeddings_endpoint(monkeypatch):
    monkeypatch.setattr(settings, "embeddings_backend", "openai")
    monkeypatch.setattr(settings, "llm_base_url", "http://embeddings.test/v1")
    provider = Embeddings()
    provider.backend = "openai"
    captured: dict = {}

    def fake_post(url: str, **kwargs):
        captured["url"] = url
        captured["headers"] = kwargs.get("headers") or {}
        captured["json"] = kwargs.get("json")
        return _Response({"data": [{"embedding": [0.4, 0.5]}]})

    monkeypatch.setattr(httpx, "post", fake_post)
    vectors = provider.embed(["hola"])
    assert vectors == [[0.4, 0.5]]
    assert captured["url"].endswith("/embeddings")
    assert captured["json"]["input"] == ["hola"]


def test_probe_dimension_uses_the_model(monkeypatch):
    monkeypatch.setattr(settings, "embeddings_backend", "ollama")
    provider = Embeddings()
    provider.backend = "ollama"
    monkeypatch.setattr(httpx, "post", lambda url, **kwargs: _Response({"embeddings": [[0.0] * 5]}))
    assert provider.probe_dimension() == 5


def test_rebuild_index_reports_dimension_mismatch(monkeypatch, client):
    from app import embeddings as embeddings_module

    monkeypatch.setattr(embeddings_module.embeddings, "backend", "ollama")
    monkeypatch.setattr(embeddings_module.embeddings, "embed",
                        lambda texts: [[0.0] * (settings.vector_dim + 3) for _ in texts])
    with SessionLocal() as db:
        with pytest.raises(EmbeddingsError) as error:
            rag.rebuild_index(db)
    assert "dimensiones" in str(error.value)


def test_knowledge_documents_are_indexed_with_vectors(client):
    with SessionLocal() as db:
        document = db.query(KnowledgeDoc).first()
        assert document is not None
        assert document.embedding is not None and len(document.embedding) == settings.vector_dim
