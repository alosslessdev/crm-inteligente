"""Cliente Jev/SystemOne: clasificación por decisiones tipadas (Cloudflare Clef).

El modelo de decisiones recibe el estado (el mensaje del cliente) y un esquema de preguntas
tipadas (`choice`, `score`, `noul`) y devuelve una probabilidad por opción: no genera texto ni
hay que parsear la respuesta. Es la API que usan Clef y Clef-Flash.

Ejemplo de petición:

    POST {CLEF_BASE_URL}
    {"model": "clef-flash",
     "state": "el texto del cliente",
     "questions": {"intent": {"type": "choice", "criteria": {...}}, ...}}

La respuesta trae `answers` con una entrada por pregunta: `choice` (opción elegida, confianza y
probabilidades), `score` (opción ordenada elegida) y `noul` (probabilidad de que sea cierto).
"""
from __future__ import annotations

import time

import httpx

from .config import settings
from .llm_provider import InferenceError

INTENT_CRITERIA = {
    "consulta_pedido": "Consulta el estado de un pedido, un envío o una entrega.",
    "soporte_tecnico": "Problema técnico, error de acceso o dificultad para usar el servicio.",
    "cotizacion": "Pide precios, planes, presupuesto o una demostración comercial.",
    "cancelacion": "Quiere cancelar, devolver o dar de baja un servicio o cobro.",
    "queja": "Se queja del servicio, está molesto o exige una revisión.",
    "actualizar_contacto": "Quiere cambiar sus datos de contacto: correo, teléfono o empresa.",
    "saludo": "Solo saluda, agradece o se despide, sin pedir nada concreto.",
    "dato_sensible": "Comparte o pide datos personales, tarjetas, cuentas o contraseñas.",
    "solicita_humano": "Pide hablar con una persona o un agente humano.",
    "consulta_general": "Duda general sobre el servicio que no encaja en las anteriores.",
}

CATEGORY_CRITERIA = {
    "postventa": "Pedidos, entregas, devoluciones y|Postventa.",
    "soporte": "Ayuda con el uso del servicio, incidencias y errores.",
    "ventas": "Precios, planes, contratación y oportunidades comerciales.",
    "general": "Consulta general sin un área claramente definida.",
}

PRIORITY_CRITERIA = ["baja", "media", "alta"]

REQUEST_TYPE_CRITERIA = {
    "consulta": "Solo pide información.",
    "accion": "Pide que el CRM haga algo: consultar un pedido, actualizar datos o gestionar algo.",
    "reclamo": "Reclama un problema, un cobro o un servicio.",
    "venta": "Consulta o muestra interés comercial.",
    "soporte": "Pide ayuda para resolver un problema.",
    "seguimiento": "Pregunta por el estado de algo ya solicitado.",
    "saludo": "Mensaje de cortesía sin contenido relevante.",
    "no_consulta": "No es una consulta ni un reclamo: spam, publicidad no solicitada, phishing, "
                   "cadenas, avisos automáticos o mensajes sin solicitud concreta; no requiere respuesta.",
}

AGENT_CRITERIA = {
    "soporte": "Dudas y problemas técnicos: agente de soporte.",
    "ventas": "Precios, planes y oportunidades: agente de ventas.",
    "ejecutor": "Pedidos, datos de contacto o solicitudes concretas: agente ejecutor.",
    "humano": "El caso necesita una persona: intervención humana.",
    "ninguno": "No requiere respuesta automática: spam, publicidad o aviso automático.",
}

ESCALATE_CRITERIA = {
    "true": "El caso requiere intervención humana: queja, cancelación, dato sensible, "
            "petición explícita de persona, o falta de información para resolverlo.",
    "false": "El caso se puede resolver con la base de conocimiento, con una acción automática, "
             "o es no_consulta (spam/publicidad) y no se responde.",
}

QUESTIONS: dict[str, dict] = {
    "intent": {
        "type": "choice",
        "instructions": "¿Cuál es la intención principal del mensaje del cliente?",
        "criteria": INTENT_CRITERIA,
    },
    "category": {
        "type": "choice",
        "instructions": "¿A qué área del CRM pertenece la solicitud?",
        "criteria": CATEGORY_CRITERIA,
    },
    "priority": {
        "type": "score",
        "instructions": "¿Qué prioridad tiene el mensaje?",
        "criteria": PRIORITY_CRITERIA,
    },
    "tipo_solicitud": {
        "type": "choice",
        "instructions": "¿Qué tipo de solicitud es?",
        "criteria": REQUEST_TYPE_CRITERIA,
    },
    "agente": {
        "type": "choice",
        "instructions": "¿Qué agente debe atender el mensaje?",
        "criteria": AGENT_CRITERIA,
    },
    "escalar": {
        "type": "noul",
        "instructions": "¿Hace falta que intervenga una persona?",
        "criteria": ESCALATE_CRITERIA,
    },
}


MAX_STATE_TEXT = 2000


def build_request(text: str, channel: str, contact_name: str, history: list[dict] | None = None) -> dict:
    """Construye el cuerpo de la petición SystemOne.

    Recorta el texto a `MAX_STATE_TEXT` para no superar el batch físico del servidor Clef
    cuando llegan correos largos (por ejemplo notificaciones o hilos extensos).
    """
    state: dict = {"mensaje": (text or "").strip()[:MAX_STATE_TEXT], "canal": channel}
    if contact_name:
        state["cliente"] = contact_name
    if history:
        state["historial"] = [f"{item.get('sender', '?')}: {item.get('text', '')[:200]}"
                              for item in history[-4:]]
    return {"model": settings.clef_model, "state": state, "questions": QUESTIONS}


def _probabilities(answer: dict) -> dict[str, float]:
    raw = answer.get("probabilities") or {}
    return {str(key): float(value) for key, value in raw.items() if isinstance(value, (int, float))}


def _legend_labels(legend) -> dict[str, str]:
    """La leyenda puede venir como lista o como diccionario {índice: etiqueta}."""
    if isinstance(legend, dict):
        return {str(key): str(value) for key, value in legend.items()}
    if isinstance(legend, list):
        return {str(index): str(value) for index, value in enumerate(legend)}
    return {}


def _nearest_legend(labels: dict[str, str], score: float) -> str | None:
    best_key, best_distance = None, None
    for key, label in labels.items():
        try:
            distance = abs(float(key) - score)
        except ValueError:
            continue
        if best_distance is None or distance < best_distance:
            best_key, best_distance = key, distance
    return labels.get(best_key) if best_key is not None else None


def _choice(answer: dict, valid: tuple[str, ...] | list[str], default: str) -> tuple[str, float]:
    """Devuelve (opción elegida, confianza) de una respuesta de tipo `choice` o `score`."""
    if not isinstance(answer, dict):
        return default, 0.0
    labels = _legend_labels(answer.get("legend"))
    probabilities = _probabilities(answer)

    value = answer.get("choice")
    if value is None:
        score = answer.get("score")
        if isinstance(score, bool):
            value = None
        elif isinstance(score, (int, float)):
            # El servidor devuelve un score continuo sobre la escala de la leyenda.
            value = labels.get(str(int(round(float(score))))) or _nearest_legend(labels, float(score))
        elif isinstance(score, str):
            value = score
    if value is None and probabilities:
        best_key = max(probabilities, key=probabilities.get)
        value = labels.get(best_key, best_key)

    chosen = str(value) if value is not None else default
    if chosen not in valid:
        chosen = default
    confidence = answer.get("confidence")
    if not isinstance(confidence, (int, float)) or isinstance(confidence, bool):
        confidence = probabilities.get(chosen)
        if confidence is None:
            for key, label in labels.items():
                if label == chosen:
                    confidence = probabilities.get(key)
                    break
        confidence = confidence or 0.0
    return chosen, round(float(confidence), 4)


def _probability_true(answer: dict) -> float:
    """Probabilidad de que una respuesta de tipo `noul` sea cierta."""
    if isinstance(answer, bool):
        return 1.0 if answer else 0.0
    if isinstance(answer, (int, float)):
        return float(answer)
    if not isinstance(answer, dict):
        return 0.0
    for key in ("probability", "probability_true", "value", "noul", "score", "confidence"):
        value = answer.get(key)
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return float(value)
    probabilities = _probabilities(answer)
    if probabilities:
        return probabilities.get("true", max(probabilities.values()))
    return 0.0


def _post_with_retry(body: dict) -> dict:
    """Llama al servidor Jev/SystemOne tolerando que el modelo aún esté cargando (503)."""
    deadline = time.monotonic() + settings.clef_timeout
    delay = 3.0
    while True:
        try:
            response = httpx.post(settings.clef_base_url, json=body,
                                  timeout=min(60.0, settings.clef_timeout))
        except httpx.HTTPError as exc:
            raise InferenceError(f"el servidor Jev/SystemOne falló: {exc}") from exc
        if response.status_code in {429, 500, 502, 503}:
            if time.monotonic() + delay >= deadline:
                raise InferenceError(
                    f"el servidor Jev/SystemOne no está listo (HTTP {response.status_code})")
            time.sleep(delay)
            delay = min(delay * 1.5, 15.0)
            continue
        response.raise_for_status()
        return response.json()


def classify(text: str, channel: str = "web", contact_name: str = "",
             history: list[dict] | None = None) -> dict:
    """Clasifica el mensaje con el servidor Jev/SystemOne configurado."""
    body = build_request(text, channel, contact_name, history)
    try:
        payload = _post_with_retry(body)
    except ValueError as exc:
        raise InferenceError(f"respuesta inválida del servidor Jev/SystemOne: {exc}") from exc

    answers = payload.get("answers") or {}
    intent, intent_confidence = _choice(answers.get("intent", {}), tuple(INTENT_CRITERIA), "consulta_general")
    category, _ = _choice(answers.get("category", {}), tuple(CATEGORY_CRITERIA), "general")
    priority, _ = _choice(answers.get("priority", {}), PRIORITY_CRITERIA, "media")
    request_type, _ = _choice(answers.get("tipo_solicitud", {}), tuple(REQUEST_TYPE_CRITERIA), "consulta")
    agent, _ = _choice(answers.get("agente", {}), tuple(AGENT_CRITERIA), "soporte")
    escalate_probability = _probability_true(answers.get("escalar", {}))

    return {
        "intent": intent,
        "category": category,
        "priority": priority,
        "tipo_solicitud": request_type,
        "confidence": intent_confidence,
        "agente_sugerido": agent,
        "requiere_autorizacion": escalate_probability >= settings.clef_escalation_probability,
        "entidades": {},
        "razon": "decisión del modelo Jev/SystemOne",
        "source": "clef",
        "probabilidad_escalado": round(escalate_probability, 4),
    }
