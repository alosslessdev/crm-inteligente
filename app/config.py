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

        # JEV: motor de inferencia del clasificador y de los agentes.
        # opencode (por defecto) | openai (API compatible) | clef (Jev/SystemOne) | heuristico
        self.jev_engine = os.getenv("JEV_ENGINE", "opencode").lower()
        self.jev_model = os.getenv("JEV_MODEL", "opencode/deepseek-v4.1-flash-free")
        self.jev_timeout = float(os.getenv("JEV_TIMEOUT", "60"))
        self.opencode_bin = os.getenv("OPENCODE_BIN", "opencode")
        self.opencode_workdir = os.getenv("OPENCODE_WORKDIR", str(ROOT / "data" / "opencode"))

        # Servidor Jev/SystemOne (Cloudflare Clef / Clef-Flash o compatible).
        self.clef_base_url = os.getenv("CLEF_BASE_URL", "http://127.0.0.1:8081/v1/systemone")
        self.clef_model = os.getenv("CLEF_MODEL", "clef-flash")
        # En CPU una decisión de Clef-Flash tarda 30-50 s; con GPU, pocos segundos.
        self.clef_timeout = float(os.getenv("CLEF_TIMEOUT", "180"))
        # Probabilidad mínima de la respuesta `noul` ("¿hace falta una persona?") para derivar
        # el caso a un humano. Calibrado con el conjunto de evaluación (docs/EVALUACION_JEV.md).
        self.clef_escalation_probability = float(os.getenv("CLEF_ESCALATION_PROBABILITY", "0.7"))

        # Motor de los agentes ejecutores. Si no se define, se usa el mismo que JEV.
        # Útil cuando JEV clasifica con un modelo de decisiones (clef) y los agentes
        # necesitan un modelo generativo.
        self.agent_engine_explicit = os.getenv("AGENT_ENGINE", "").lower()

        # Motor alternativo compatible con OpenAI (Ollama, vLLM, OpenAI…).
        self.llm_base_url = os.getenv("LLM_BASE_URL", "").rstrip("/")
        self.llm_api_key = os.getenv("LLM_API_KEY", "")
        self.llm_model = os.getenv("LLM_MODEL", "gpt-4o-mini")
        self.llm_timeout = float(os.getenv("LLM_TIMEOUT", "8"))

        self.escalation_confidence = float(os.getenv("ESCALATION_CONFIDENCE", "0.62"))
        self.rag_min_score = float(os.getenv("RAG_MIN_SCORE", "0.16"))
        self.vector_dim = int(os.getenv("VECTOR_DIM", "256"))

        # Embeddings de la base de conocimiento: auto | ollama | openai | hash
        self.embeddings_backend = os.getenv("EMBEDDINGS_BACKEND", "auto").lower()
        self.embeddings_model = os.getenv("EMBEDDINGS_MODEL", "")
        self.embeddings_base_url = os.getenv("EMBEDDINGS_BASE_URL", "").rstrip("/")
        self.embeddings_api_key = os.getenv("EMBEDDINGS_API_KEY", "")
        self.embeddings_timeout = float(os.getenv("EMBEDDINGS_TIMEOUT", "30"))

        # Colas y eventos: Redis para procesar mensajes entrantes y difundir respuestas.
        self.redis_url = os.getenv("REDIS_URL", "redis://localhost:6379/0")
        self.queue_backend = os.getenv("QUEUE_BACKEND", "redis").lower()  # redis|sync
        # Compromiso de respuesta del equipo humano (SLA) por prioridad del ticket.
        self.sla_minutes_alta = int(os.getenv("SLA_MINUTOS_ALTA", "15"))
        self.sla_minutes_media = int(os.getenv("SLA_MINUTOS_MEDIA", "240"))
        self.sla_minutes_baja = int(os.getenv("SLA_MINUTOS_BAJA", "1440"))
        self.worker_max_attempts = int(os.getenv("WORKER_MAX_ATTEMPTS", "3"))
        self.secret_key = os.getenv("SECRET_KEY", "cambiar-esta-clave-en-produccion")
        self.webhook_token = os.getenv("CHANNEL_WEBHOOK_TOKEN", "")
        self.token_ttl_hours = int(os.getenv("TOKEN_TTL_HOURS", "12"))

        # Canales externos (opcionales): sin credenciales el envío se registra como omitido.
        self.whatsapp_token = os.getenv("WHATSAPP_TOKEN", "")
        self.whatsapp_phone_id = os.getenv("WHATSAPP_PHONE_ID", "")
        self.whatsapp_verify_token = os.getenv("WHATSAPP_VERIFY_TOKEN", "crm-verify")
        # WhatsApp: "meta" (Cloud API) o "baileys" (puente local por QR).
        self.whatsapp_provider = os.getenv("WHATSAPP_PROVIDER", "meta").lower()
        self.whatsapp_bridge_url = os.getenv("WHATSAPP_BRIDGE_URL", "http://127.0.0.1:8091").rstrip("/")
        self.whatsapp_bridge_token = os.getenv("WHATSAPP_BRIDGE_TOKEN", "")
        self.gmail_token = os.getenv("GMAIL_TOKEN", "")
        # OAuth de Gmail: con client_id + client_secret + refresh_token el CRM renueva el
        # access token automáticamente (ver scripts/gmail_oauth_setup.py).
        self.gmail_client_id = os.getenv("GMAIL_CLIENT_ID", "")
        self.gmail_client_secret = os.getenv("GMAIL_CLIENT_SECRET", "")
        self.gmail_refresh_token = os.getenv("GMAIL_REFRESH_TOKEN", "")
        self.gmail_topic = os.getenv("GMAIL_TOPIC", "")
        # Etiquetas de Gmail que disparan notificaciones y se aceptan como entrantes.
        # Por ejemplo "INBOX,SPAM" para vigilar también la carpeta de spam.
        self.gmail_watch_labels = [
            item.strip().upper()
            for item in os.getenv("GMAIL_WATCH_LABELS", "INBOX").split(",")
            if item.strip()
        ]

    @property
    def uses_model(self) -> bool:
        return self.jev_engine in {"opencode", "openai"}

    @property
    def agent_engine(self) -> str:
        """Motor de los agentes: el explícito si lo hay, si no el mismo que JEV."""
        return self.agent_engine_explicit or self.jev_engine

    @property
    def uses_agent_model(self) -> bool:
        """Los agentes necesitan un modelo generativo (no sirve un modelo de decisiones)."""
        return self.agent_engine in {"opencode", "openai"}


settings = Settings()
