"""Configuración central del CRM. Todas las variables tienen valor por defecto
para que el proyecto funcione sin servicios externos."""
from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class Settings:
    def __init__(self) -> None:
        self.root = ROOT
        self.db_path = Path(os.getenv("CRM_DB_PATH", str(ROOT / "data" / "crm.db")))
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.database_url = os.getenv("DATABASE_URL", f"sqlite:///{self.db_path}")

        # Inferencia: si no hay base_url, se usa el clasificador determinístico local.
        self.llm_base_url = os.getenv("LLM_BASE_URL", "").rstrip("/")
        self.llm_api_key = os.getenv("LLM_API_KEY", "")
        self.llm_model = os.getenv("LLM_MODEL", "gpt-4o-mini")
        self.llm_timeout = float(os.getenv("LLM_TIMEOUT", "8"))

        self.escalation_confidence = float(os.getenv("ESCALATION_CONFIDENCE", "0.62"))
        self.rag_min_score = float(os.getenv("RAG_MIN_SCORE", "0.16"))
        self.secret_key = os.getenv("SECRET_KEY", "cambiar-esta-clave-en-produccion")
        self.webhook_token = os.getenv("CHANNEL_WEBHOOK_TOKEN", "")
        self.token_ttl_hours = int(os.getenv("TOKEN_TTL_HOURS", "12"))

    @property
    def uses_llm(self) -> bool:
        return bool(self.llm_base_url)


settings = Settings()
