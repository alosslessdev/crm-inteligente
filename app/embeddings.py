"""Embeddings para la base de conocimiento.

Motores:
- ``ollama``  : `POST {base}/api/embed` (o `/api/embeddings`) con un modelo local.
- ``openai``  : `POST {base}/embeddings`, compatible con OpenAI.
- ``hash``    : respaldo determinista TF-IDF con hashing, sin red.

La dimensión de los vectores debe coincidir con la columna `knowledge_docs.embedding`
(`VECTOR_DIM`); si no coincide, `reindex_embeddings` recrea la columna y recalcula los vectores.
"""
from __future__ import annotations

import hashlib
import math
import os
import re
from collections import Counter

import httpx

from .config import settings

TOKEN_RE = re.compile(r"[a-z0-9áéíóúñ]+")


class EmbeddingsError(RuntimeError):
    """El proveedor de embeddings no pudo producir vectores utilizables."""


def _normalize(text: str) -> str:
    import unicodedata

    text = unicodedata.normalize("NFD", text.lower())
    return "".join(ch for ch in text if unicodedata.category(ch) != "Mn")


def _tokens(text: str) -> list[str]:
    return TOKEN_RE.findall(_normalize(text))


class Embeddings:
    """Proveedor de embeddings con estado (el respaldo hash necesita el IDF del corpus)."""

    def __init__(self) -> None:
        self._detected_model = ""
        self.backend = self._resolve_backend()
        self.idf: dict[str, float] = {}
        self._dimension: int | None = settings.vector_dim if self.backend == "hash" else None

    # ---------- selección de motor ----------
    def _resolve_backend(self) -> str:
        configured = settings.embeddings_backend
        if configured in {"ollama", "openai", "hash"}:
            return configured
        model = self._detect_ollama_embedding()
        if model:
            self._detected_model = model
            return "ollama"
        if settings.llm_base_url:
            return "openai"
        return "hash"

    def _detect_ollama_embedding(self) -> str:
        """Busca en Ollama un modelo de embeddings disponible (nomic-embed-text, etc.)."""
        base = (settings.embeddings_base_url or "http://localhost:11434").rstrip("/")
        try:
            response = httpx.get(f"{base}/api/tags", timeout=1.5)
            response.raise_for_status()
            models = response.json().get("models", []) or []
        except Exception:
            return ""
        for model in models:
            name = str(model.get("name") or model.get("model") or "")
            if "embed" in name.lower():
                return name
        return ""

    @property
    def dimension(self) -> int:
        return self._dimension or settings.vector_dim

    def backend_name(self) -> str:
        return self.backend

    # ---------- API ----------
    def fit(self, documents: list[str]) -> None:
        """Calcula el IDF del corpus (solo lo usa el respaldo hash)."""
        if self.backend != "hash":
            return
        total = len(documents)
        frequency: Counter[str] = Counter()
        for document in documents:
            frequency.update(set(_tokens(document)))
        self.idf = {token: math.log((1 + total) / (1 + count)) + 1.0 for token, count in frequency.items()}

    def embed(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        if self.backend == "hash":
            return [self._hash_vector(text) for text in texts]
        vectors = self._remote(texts)
        self._dimension = len(vectors[0])
        return vectors

    def embed_one(self, text: str) -> list[float]:
        return self.embed([text])[0]

    def probe_dimension(self) -> int:
        """Dimensión del modelo; en el respaldo hash es la configurada."""
        if self.backend == "hash":
            return settings.vector_dim
        if self._dimension is None:
            try:
                self.embed_one("prueba de dimensión")
            except Exception:
                return settings.vector_dim
        return self._dimension or settings.vector_dim

    # ---------- motores remotos ----------
    def _remote(self, texts: list[str]) -> list[list[float]]:
        if self.backend == "ollama":
            return self._ollama(texts)
        return self._openai(texts)

    def _ollama(self, texts: list[str]) -> list[list[float]]:
        base = (settings.embeddings_base_url or "http://localhost:11434").rstrip("/")
        model = settings.embeddings_model or self._detected_model or "nomic-embed-text"
        timeout = settings.embeddings_timeout
        try:
            response = httpx.post(f"{base}/api/embed", json={"model": model, "input": texts},
                                  timeout=timeout)
            response.raise_for_status()
            data = response.json()
            vectors = data.get("embeddings")
            if vectors:
                return [[float(value) for value in vector] for vector in vectors]
        except httpx.HTTPError:
            pass
        vectors = []
        for text in texts:
            response = httpx.post(f"{base}/api/embeddings", json={"model": model, "prompt": text},
                                  timeout=timeout)
            response.raise_for_status()
            vectors.append([float(value) for value in response.json()["embedding"]])
        return vectors

    def _openai(self, texts: list[str]) -> list[list[float]]:
        base = (settings.embeddings_base_url or settings.llm_base_url).rstrip("/")
        model = settings.embeddings_model or "text-embedding-3-small"
        timeout = settings.embeddings_timeout
        if not base:
            raise EmbeddingsError("EMBEDDINGS_BASE_URL o LLM_BASE_URL no configurados")
        headers = {"Content-Type": "application/json"}
        api_key = settings.embeddings_api_key or settings.llm_api_key
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        response = httpx.post(f"{base}/embeddings", headers=headers,
                              json={"model": model, "input": texts}, timeout=timeout)
        response.raise_for_status()
        payload = response.json()
        if "data" in payload:
            return [[float(value) for value in item["embedding"]] for item in payload["data"]]
        return [[float(value) for value in payload["embedding"]]]

    # ---------- respaldo determinista ----------
    def _hash_vector(self, text: str) -> list[float]:
        counts = Counter(_tokens(text))
        vector = [0.0] * settings.vector_dim
        for token, count in counts.items():
            digest = hashlib.sha1(token.encode()).digest()
            bucket = int.from_bytes(digest[:2], "big") % settings.vector_dim
            sign = 1.0 if digest[2] % 2 == 0 else -1.0
            vector[bucket] += sign * (1.0 + math.log(count)) * self.idf.get(token, 1.0)
        norm = math.sqrt(sum(value * value for value in vector))
        return [value / norm for value in vector] if norm else vector


embeddings = Embeddings()
