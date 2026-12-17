"""JEV: clasificador de mensajes de clientes.

Determina intención, categoría, prioridad, tipo de solicitud, entidades y agente sugerido.
El motor por defecto es opencode (`JEV_ENGINE=opencode`); ante cualquier fallo del modelo se
usa un respaldo determinístico que queda marcado como `fallback_heuristico`.
"""
from __future__ import annotations

import re
import unicodedata

from .config import settings
from . import jev_client
from .llm_provider import complete_json

INTENTS = (
    "consulta_pedido", "soporte_tecnico", "cotizacion", "cancelacion", "queja",
    "actualizar_contacto", "saludo", "dato_sensible", "solicita_humano", "consulta_general",
)
CATEGORIES = ("postventa", "soporte", "ventas", "general")
PRIORITIES = ("alta", "media", "baja")
REQUEST_TYPES = ("consulta", "accion", "reclamo", "venta", "soporte", "seguimiento", "saludo",
                 "no_consulta")
AGENTS = ("soporte", "ventas", "ejecutor", "humano", "ninguno")
ENTITY_KEYS = ("codigo_pedido", "email", "telefono", "empresa", "producto")

ESCALATE_INTENTS = {"queja", "cancelacion", "dato_sensible", "solicita_humano"}

SYSTEM_PROMPT = f"""Eres JEV, el clasificador de mensajes entrantes de un CRM de atención al cliente.
Analiza el mensaje y responde ÚNICAMENTE con un objeto JSON, sin texto adicional ni vallas de código.

Esquema obligatorio:
{{
  "intent": uno de {list(INTENTS)},
  "category": una de {list(CATEGORIES)},
  "priority": una de {list(PRIORITIES)},
  "tipo_solicitud": uno de {list(REQUEST_TYPES)},
  "confidence": número entre 0 y 1,
  "agente_sugerido": uno de {list(AGENTS)},
  "requiere_autorizacion": booleano,
  "entidades": objeto con claves opcionales {list(ENTITY_KEYS)} y valores string,
  "razon": explicación breve en español
}}

Reglas:
- "dato_sensible" si el cliente comparte o pide datos personales, tarjetas, cuentas o contraseñas.
- "solicita_humano" si pide explícitamente hablar con una persona.
- "queja" y "cancelacion" siempre con prioridad "alta".
- Usa "agente_sugerido": "ejecutor" para pedidos, datos de contacto o solicitudes concretas;
  "ventas" para precios, planes o demos; "soporte" para dudas y problemas técnicos;
  "humano" si el caso requiere autorización o es sensible.
- Usa "tipo_solicitud": "no_consulta" y "agente_sugerido": "ninguno" cuando el mensaje no sea
  una consulta ni un reclamo: spam, publicidad no solicitada, phishing, cadenas o avisos
  automáticos. Elige la intención que mejor describa el contenido sin forzar una consulta.
- Baja la confianza si el mensaje es ambiguo, incompleto o mezcla varias intenciones.
- Extrae en "entidades" solo lo que aparezca literalmente en el mensaje."""


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFD", text.lower())
    return "".join(ch for ch in text if unicodedata.category(ch) != "Mn")


USER_PROMPT_HEAD = "Canal: {channel}\nCliente: {contact_name}\n"
USER_PROMPT_HISTORY_HEAD = "Historial reciente:\n"
USER_PROMPT_HISTORY_ITEM = "- {sender}: {text[:200]}"
USER_PROMPT_TAIL = "Mensaje a clasificar: {text}"

USER_PROMPT_TEMPLATE = (
    "Canal: {channel}\n"
    "Cliente: {contact_name} (si está vacío se usa 'desconocido')\n"
    "Historial reciente: (bloque opcional, solo si hay historial; últimos 4 mensajes de history[-4:])\n"
    "- {sender}: {text[:200]} (un renglón por mensaje; texto recortado a 200 caracteres)\n"
    "Mensaje a clasificar: {text}"
)


def _build_user_prompt(text: str, channel: str, contact_name: str, history: list[dict]) -> str:
    prompt = (USER_PROMPT_HEAD
              .replace("{channel}", f"{channel}")
              .replace("{contact_name}", f"{contact_name or 'desconocido'}"))
    if history:
        items = [
            USER_PROMPT_HISTORY_ITEM
            .replace("{sender}", f"{item.get('sender', '?')}")
            .replace("{text[:200]}", f"{item.get('text', '')[:200]}")
            for item in history[-4:]
        ]
        prompt += USER_PROMPT_HISTORY_HEAD + "\n".join(items) + "\n"
    return prompt + USER_PROMPT_TAIL.replace("{text}", f"{text}")


def _normalize_output(data: dict) -> dict:
    intent = str(data.get("intent", "consulta_general"))
    if intent not in INTENTS:
        intent = "consulta_general"
    category = str(data.get("category", "general"))
    if category not in CATEGORIES:
        category = "general"
    priority = str(data.get("priority", "media"))
    if priority not in PRIORITIES:
        priority = "media"
    request_type = str(data.get("tipo_solicitud", "consulta"))
    if request_type not in REQUEST_TYPES:
        request_type = "consulta"
    agent = str(data.get("agente_sugerido", "soporte"))
    if agent not in AGENTS:
        agent = "soporte"
    try:
        confidence = float(data.get("confidence", 0.5))
    except (TypeError, ValueError):
        confidence = 0.5
    confidence = round(max(0.0, min(confidence, 1.0)), 2)
    entities_raw = data.get("entidades") or {}
    entities = {
        key: str(value).strip()
        for key, value in entities_raw.items()
        if key in ENTITY_KEYS and isinstance(value, (str, int, float)) and str(value).strip()
    }
    return {
        "intent": intent,
        "category": category,
        "priority": priority,
        "tipo_solicitud": request_type,
        "confidence": confidence,
        "agente_sugerido": agent,
        "requiere_autorizacion": bool(data.get("requiere_autorizacion", False)),
        "entidades": entities,
        "razon": str(data.get("razon", ""))[:300],
    }


def escalation_policy(classification: dict, clef_probability_threshold: float | None = None) -> bool:
    """Regla única de derivación a humano.

    Con un modelo de decisiones (Clef) la probabilidad de la pregunta "¿hace falta una
    persona?" decide el escalado; el umbral se puede mover para calibrarlo. `None` usa
    `settings.clef_escalation_probability`.
    """
    # Lo que no es una consulta ni un reclamo (spam/publicidad/avisos) no se responde
    # ni se escala a un humano.
    if classification.get("tipo_solicitud") == "no_consulta":
        return False
    probability = classification.get("probabilidad_escalado")
    if probability is not None:
        threshold = (settings.clef_escalation_probability
                     if clef_probability_threshold is None else clef_probability_threshold)
        if float(probability) >= threshold:
            return True
        return (
            classification["intent"] in ESCALATE_INTENTS
            or classification["agente_sugerido"] == "humano"
            or classification["confidence"] < settings.escalation_confidence
        )
    return (
        classification["intent"] in ESCALATE_INTENTS
        or classification["agente_sugerido"] == "humano"
        or classification["requiere_autorizacion"]
        or classification["confidence"] < settings.escalation_confidence
    )


def prompt_payload() -> dict:
    """Información completa del prompt activo de JEV, desde la fuente de verdad."""
    example_history = [
        {"sender": "cliente", "text": "Hola, hice un pedido la semana pasada."},
        {"sender": "ia", "text": "Claro, ¿me compartes tu código de pedido?"},
        {"sender": "cliente", "text": "Es el PED-1042."},
        {"sender": "ia", "text": "Gracias, estoy revisando su estado."},
        {"sender": "cliente", "text": "¿Dónde está mi pedido PED-1042?"},
    ]
    model = settings.clef_model if settings.jev_engine == "clef" else settings.jev_model
    return {
        "engine": settings.jev_engine,
        "model": model,
        "system_prompt": SYSTEM_PROMPT,
        "user_prompt_template": USER_PROMPT_TEMPLATE,
        "example_user_prompt": _build_user_prompt(
            "¿Dónde está mi pedido PED-1042?", "web", "Cliente Demo", example_history
        ),
        "notes": [
            "El motor 'heuristico' y el respaldo 'fallback_heuristico' no usan prompt ni "
            "modelo: clasifican con reglas determinísticas en app/jev.py.",
            "El motor 'clef' no usa este prompt de sistema: envía las preguntas de decisión "
            "definidas en app/jev_client.py (QUESTIONS).",
        ],
    }


def classify(text: str, channel: str = "web", contact_name: str = "",
             history: list[dict] | None = None) -> dict:
    """Clasifica con el motor configurado y aplica la política de escalado."""
    if settings.jev_engine == "clef":
        try:
            result = jev_client.classify(text, channel, contact_name, history)
            # Las entidades (código de pedido, correo, teléfono) las extraemos del texto:
            # el modelo de decisiones clasifica, no extrae.
            result["entidades"] = _extract_entities(text)
            result["escalate"] = escalation_policy(result)
            return result
        except Exception:
            pass
    elif settings.jev_engine != "heuristico":
        try:
            data = complete_json(
                SYSTEM_PROMPT,
                _build_user_prompt(text, channel, contact_name, history or []),
                engine=settings.jev_engine,
            )
            result = _normalize_output(data)
            result["source"] = settings.jev_engine
            result["escalate"] = escalation_policy(result)
            return result
        except Exception:
            pass
    result = heuristic_classify(text)
    result["source"] = "fallback_heuristico"
    result["escalate"] = escalation_policy(result)
    return result


# ---------- Respaldo determinístico (sin modelo) ----------
_KEYWORDS: dict[str, tuple[str, str, tuple[str, ...]]] = {
    "consulta_pedido": ("postventa", "media", ("pedido", "orden", "envio", "entrega", "tracking", "guia")),
    "soporte_tecnico": ("soporte", "media", ("error", "falla", "fallo", "no funciona", "problema", "acceso")),
    "cotizacion": ("ventas", "media", ("precio", "costo", "cuanto cuesta", "cotizacion", "presupuesto", "demo", "plan")),
    "cancelacion": ("postventa", "alta", ("cancelar", "cancelacion", "baja", "reembolso", "devolucion")),
    "queja": ("soporte", "alta", ("queja", "reclamo", "mal servicio", "insatisfecho", "horrible", "urgente")),
    "actualizar_contacto": ("general", "baja", ("actualizar mis datos", "cambiar mi correo", "cambiar mi telefono", "nuevo correo", "nuevo numero")),
    "saludo": ("general", "baja", ("hola", "buenas", "buenos dias", "gracias", "adios")),
}
_SENSITIVE = ("numero de tarjeta", "tarjeta de credito", "numero de cuenta", "datos personales",
              "compartir mi contrasena", "mi contrasena es", "rfc", "cedula")
_HUMAN = ("humano", "persona real", "agente humano", "supervisor", "operador", "atencion humana")
_SPAM = (
    "ganaste", "premio", "loteria", "bitcoin", "criptomoneda", "prestamo",
    "haz clic", "haga clic", "verifica tu cuenta", "cuenta suspendida",
    "herencia", "trabajo desde casa", "dinero facil", "inversion garantizada",
    "casino", "apuesta", "viagra", "phishing", "seo gratis", "reclama tu",
)


def heuristic_classify(text: str) -> dict:
    clean = normalize(text)
    if any(word in clean for word in _SPAM):
        return {"intent": "consulta_general", "category": "general", "priority": "baja",
                "tipo_solicitud": "no_consulta", "confidence": 0.9, "agente_sugerido": "ninguno",
                "requiere_autorizacion": False, "entidades": {},
                "razon": "no es consulta ni reclamo: spam o publicidad"}
    if any(word in clean for word in _SENSITIVE):
        return {"intent": "dato_sensible", "category": "general", "priority": "alta",
                "tipo_solicitud": "reclamo", "confidence": 0.93, "agente_sugerido": "humano",
                "requiere_autorizacion": True, "entidades": {}, "razon": "datos sensibles detectados"}
    if any(word in clean for word in _HUMAN):
        return {"intent": "solicita_humano", "category": "general", "priority": "alta",
                "tipo_solicitud": "consulta", "confidence": 0.95, "agente_sugerido": "humano",
                "requiere_autorizacion": False, "entidades": {}, "razon": "petición explícita de humano"}

    scores: list[tuple[int, str]] = []
    for intent, (_, _, keywords) in _KEYWORDS.items():
        hits = sum(1 for word in keywords if word in clean)
        if hits:
            scores.append((hits, intent))
    if not scores:
        return {"intent": "consulta_general", "category": "general", "priority": "baja",
                "tipo_solicitud": "consulta", "confidence": 0.55, "agente_sugerido": "soporte",
                "requiere_autorizacion": False, "entidades": {}, "razon": "sin intención reconocida"}

    scores.sort(reverse=True)
    hits, intent = scores[0]
    category, priority, _ = _KEYWORDS[intent]
    confidence = 0.9 if hits >= 2 else 0.74
    if len(scores) > 1 and scores[1][0] == hits:
        confidence -= 0.12
    if len(clean.split()) < 3:
        confidence -= 0.08
    confidence = round(max(0.35, min(confidence, 0.98)), 2)
    agent = {"consulta_pedido": "ejecutor", "actualizar_contacto": "ejecutor",
             "cotizacion": "ventas"}.get(intent, "soporte")
    return {"intent": intent, "category": category, "priority": priority,
            "tipo_solicitud": "accion" if agent == "ejecutor" else "consulta",
            "confidence": confidence, "agente_sugerido": agent,
            "requiere_autorizacion": False, "entidades": _extract_entities(text),
            "razon": "coincidencia por palabras clave"}


def _extract_entities(text: str) -> dict:
    entities: dict[str, str] = {}
    code = extract_code(text)
    if code:
        entities["codigo_pedido"] = code
    email = re.search(r"[\w.\-]+@[\w.\-]+\.[a-z]{2,}", text)
    if email:
        entities["email"] = email.group(0)
    phone = re.search(r"\+?\d[\d\s()\-]{6,}", text)
    if phone:
        entities["telefono"] = phone.group(0).strip()
    return entities


def extract_code(text: str) -> str | None:
    """Extrae códigos de pedido como PED-1042 o pedido 1042."""
    match = re.search(r"\b([A-Za-z]{2,6}-\d{3,6})\b", text)
    if match:
        return match.group(1).upper()
    match = re.search(r"\b(?:pedido|orden)\s*(?:n[°o]?\.?\s*)?(\d{3,6})\b", normalize(text))
    return match.group(1) if match else None
