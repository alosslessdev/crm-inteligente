"""Clasificación de mensajes: LLM compatible con OpenAI API con fallback determinístico.

Salida normalizada: intent, category, priority, confidence.
"""
from __future__ import annotations

import json
import re
import unicodedata

import httpx

from .config import settings

INTENTS: dict[str, tuple[str, str, tuple[str, ...]]] = {
    "consulta_pedido": ("postventa", "media", ("pedido", "orden", "envio", "envío", "entrega", "tracking", "guia", "pedido ", "reclamo el")),
    "soporte_tecnico": ("soporte", "media", ("error", "falla", "fallo", "no funciona", "problema", "bloqueado", "pantalla", "acceso", "contrasena", "contraseña")),
    "cotizacion": ("ventas", "media", ("precio", "costo", "cuanto cuesta", "cotizacion", "cotización", "presupuesto", "demo", "plan", "planes", "comprar")),
    "cancelacion": ("postventa", "alta", ("cancelar", "cancelacion", "cancelación", "baja", "dar de baja", "reembolso", "devolucion", "devolución")),
    "queja": ("soporte", "alta", ("queja", "reclamo", "reclamar", "mal servicio", "insatisfecho", "horrible", "empeor", "urgente", "inmediato")),
    "actualizar_contacto": ("general", "baja", ("actualizar mis datos", "cambiar mi correo", "cambiar mi telefono", "cambiar mi teléfono", "nuevo correo", "nuevo numero", "nuevo número")),
    "saludo": ("general", "baja", ("hola", "buenas", "buenos dias", "buenos días", "gracias", "adios", "adiós")),
}

SENSITIVE_WORDS = ("numero de tarjeta", "tarjeta de credito", "numero de cuenta", "datos personales", "compartir mi contrasena", "mi contrasena es", "rfc", "cedula")
HUMAN_WORDS = ("humano", "persona real", "agente humano", "supervisor", "operador", "atencion humana", "atención humana")
ESCALATE_INTENTS = {"queja", "cancelacion", "dato_sensible"}


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFD", text.lower())
    return "".join(ch for ch in text if unicodedata.category(ch) != "Mn")


def heuristic_classify(text: str) -> dict:
    clean = normalize(text)
    scores: list[tuple[int, str]] = []
    for intent, (category, priority, keywords) in INTENTS.items():
        hits = sum(1 for word in keywords if word in clean)
        if hits:
            scores.append((hits, intent))

    sensitive = any(word in clean for word in SENSITIVE_WORDS)
    human_requested = any(word in clean for word in HUMAN_WORDS)

    if sensitive:
        return {"intent": "dato_sensible", "category": "general", "priority": "alta", "confidence": 0.93, "escalate": True}
    if human_requested:
        return {"intent": "solicita_humano", "category": "general", "priority": "alta", "confidence": 0.95, "escalate": True}

    if not scores:
        return {"intent": "consulta_general", "category": "general", "priority": "baja", "confidence": 0.55, "escalate": False}

    scores.sort(reverse=True)
    best_hits, intent = scores[0]
    category, priority, _ = INTENTS[intent]
    confidence = 0.9 if best_hits >= 2 else 0.74
    if len(scores) > 1 and scores[1][0] == best_hits:
        confidence -= 0.12
    if len(clean.split()) < 3:
        confidence -= 0.08
    confidence = round(max(0.35, min(confidence, 0.98)), 2)
    return {
        "intent": intent,
        "category": category,
        "priority": priority,
        "confidence": confidence,
        "escalate": intent in ESCALATE_INTENTS or confidence < settings.escalation_confidence,
    }


def llm_classify(text: str) -> dict:
    system = (
        "Clasificas mensajes de clientes de un CRM. Responde SOLO JSON con las claves "
        "intent, category, priority, confidence (0-1). Intents permitidos: "
        "consulta_pedido, soporte_tecnico, cotizacion, cancelacion, queja, "
        "actualizar_contacto, saludo, dato_sensible, solicita_humano, consulta_general. "
        "Categorías: postventa, soporte, ventas, general. Prioridades: alta, media, baja. "
        "Marca confianza baja si el mensaje es ambiguo."
    )
    response = httpx.post(
        f"{settings.llm_base_url}/chat/completions",
        headers={"Authorization": f"Bearer {settings.llm_api_key}", "Content-Type": "application/json"},
        json={
            "model": settings.llm_model,
            "temperature": 0,
            "response_format": {"type": "json_object"},
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": text}],
        },
        timeout=settings.llm_timeout,
    )
    response.raise_for_status()
    raw = response.json()["choices"][0]["message"]["content"]
    data = json.loads(raw)
    confidence = float(data.get("confidence", 0.5))
    confidence = round(max(0.0, min(confidence, 1.0)), 2)
    intent = str(data.get("intent", "consulta_general"))
    return {
        "intent": intent,
        "category": str(data.get("category", "general")),
        "priority": str(data.get("priority", "media")),
        "confidence": confidence,
        "escalate": intent in ESCALATE_INTENTS or confidence < settings.escalation_confidence,
    }


def classify(text: str) -> dict:
    """Intenta usar el LLM configurado; ante cualquier fallo usa el clasificador local."""
    if settings.uses_llm:
        try:
            result = llm_classify(text)
            result["source"] = "llm"
            return result
        except Exception:  # disponibilidad del proveedor, formato de salida, timeouts
            pass
    result = heuristic_classify(text)
    result["source"] = "heuristico"
    return result


def extract_code(text: str) -> str | None:
    """Extrae códigos de pedido como PED-1042 o pedido 1042."""
    match = re.search(r"\b([A-Za-z]{2,6}-\d{3,6})\b", text)
    if match:
        return match.group(1).upper()
    match = re.search(r"\b(?:pedido|orden)\s*(?:n[°o]?\.?\s*)?(\d{3,6})\b", normalize(text))
    return match.group(1) if match else None
