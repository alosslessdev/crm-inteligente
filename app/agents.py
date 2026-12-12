"""Agentes ejecutores: el modelo elige la herramienta, el agente la ejecuta y audita.

Cada agente expone un subconjunto de herramientas. El flujo es:
1. selección de herramienta (modelo, con respaldo determinístico si no hay inferencia),
2. ejecución de la herramienta sobre la base de datos,
3. redacción de la respuesta (determinística si la herramienta ya la produce).
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from sqlalchemy.orm import Session

from . import rag
from .config import settings
from .db import Contact, Conversation, Opportunity, Order, Solicitud
from .jev import extract_code
from .llm_provider import complete_json

EMAIL_RE = re.compile(r"^[\w.\-]+@[\w.\-]+\.[a-z]{2,}$")
CONTACT_FIELDS = {"email": "email", "correo": "email", "telefono": "phone", "celular": "phone",
                  "whatsapp": "whatsapp", "empresa": "company", "compania": "company"}


@dataclass
class AgentResult:
    text: str
    agent: str
    action: str
    payload: dict = field(default_factory=dict)
    result: dict = field(default_factory=dict)
    escalate: bool = False
    escalation_reason: str = ""
    steps: list[dict] = field(default_factory=list)


TOOL_SPECS: dict[str, dict] = {
    "consultar_pedido": {
        "descripcion": "Consulta el estado de un pedido del cliente.",
        "argumentos": {"codigo": "código del pedido, p. ej. PED-1042"},
    },
    "actualizar_contacto": {
        "descripcion": "Actualiza un dato de contacto del cliente.",
        "argumentos": {"campo": "email|telefono|whatsapp|empresa", "valor": "nuevo valor"},
    },
    "crear_solicitud": {
        "descripcion": "Registra una solicitud del cliente (devolución, cambio, reclamo, etc.).",
        "argumentos": {"tipo": "tipo de solicitud", "descripcion": "detalle de la solicitud"},
    },
    "consultar_solicitud": {
        "descripcion": "Consulta las solicitudes registradas del cliente.",
        "argumentos": {"id": "identificador opcional de la solicitud"},
    },
    "consultar_base_conocimiento": {
        "descripcion": "Busca información en la base de conocimiento (políticas, FAQ, procedimientos).",
        "argumentos": {"pregunta": "consulta a resolver"},
    },
    "registrar_oportunidad": {
        "descripcion": "Registra una oportunidad comercial para seguimiento.",
        "argumentos": {"nota": "resumen del interés del cliente"},
    },
}

AGENT_TOOLS: dict[str, list[str]] = {
    "ejecutor": ["consultar_pedido", "actualizar_contacto", "crear_solicitud", "consultar_solicitud"],
    "soporte": ["consultar_base_conocimiento", "crear_solicitud"],
    "ventas": ["consultar_base_conocimiento", "registrar_oportunidad"],
}

AGENT_ROLES = {
    "ejecutor": "ejecutor de acciones sobre pedidos, datos de contacto y solicitudes",
    "soporte": "de soporte, que resuelve dudas con la base de conocimiento",
    "ventas": "comercial, que informa planes y registra oportunidades",
}

SELECT_SYSTEM = """Eres el agente {rol} de un CRM de atención al cliente.
Elige la ÚNICA herramienta adecuada para atender el mensaje y responde solo con JSON:
{{"herramienta": "<nombre>|ninguna", "argumentos": {{...}}, "razon": "motivo breve"}}

Herramientas disponibles:
{herramientas}

Reglas:
- Usa "ninguna" si ninguna herramienta aplica o si falta un dato imprescindible.
- No inventes valores: los argumentos deben salir del mensaje o del contexto del cliente.
- Para actualizar un dato de contacto usa el campo normalizado: email, telefono, whatsapp o empresa."""

COMPOSE_SYSTEM = """Eres un agente de atención al cliente de un CRM.
Redacta una respuesta en español, breve y clara, usando ÚNICAMENTE la información proporcionada.
Menciona la fuente documental si existe. No inventes datos ni compromisos.
Responde solo con JSON: {"respuesta": "texto para el cliente"}"""


# ---------- Herramientas ----------
def _tool_consultar_pedido(db: Session, conversation: Conversation, args: dict) -> dict:
    code = str(args.get("codigo") or "").strip().upper()
    if not code:
        return {"ok": False, "error": "codigo_de_pedido_requerido"}
    order = db.query(Order).filter(
        Order.code == code, Order.contact_id == conversation.contact_id
    ).first()
    if order is None:
        return {"ok": False, "error": "pedido_no_encontrado_para_el_contacto"}
    return {
        "ok": True,
        "data": {"codigo": order.code, "producto": order.product, "estado": order.status, "total": order.total},
        "respuesta": f"Pedido {order.code}: {order.product}. Estado actual: {order.status}. Total: {order.total:.2f}.",
    }


def _tool_actualizar_contacto(db: Session, conversation: Conversation, args: dict) -> dict:
    raw_field = str(args.get("campo") or "").strip().lower()
    field_name = CONTACT_FIELDS.get(raw_field)
    value = str(args.get("valor") or "").strip()
    if field_name is None:
        return {"ok": False, "error": f"campo_no_permitido:{raw_field}"}
    if not value:
        return {"ok": False, "error": "valor_requerido"}
    if field_name == "email" and not EMAIL_RE.match(value):
        return {"ok": False, "error": "email_invalido"}
    contact = db.get(Contact, conversation.contact_id)
    setattr(contact, field_name, value)
    db.flush()
    return {
        "ok": True,
        "data": {"campo": field_name, "valor": value},
        "respuesta": f"Actualicé tus datos: {field_name} = {value}.",
    }


def _tool_crear_solicitud(db: Session, conversation: Conversation, args: dict) -> dict:
    tipo = str(args.get("tipo") or "").strip() or "general"
    descripcion = str(args.get("descripcion") or "").strip()
    if not descripcion:
        return {"ok": False, "error": "descripcion_requerida"}
    solicitud = Solicitud(contact_id=conversation.contact_id, conversation_id=conversation.id,
                          tipo=tipo[:60], descripcion=descripcion[:500], estado="recibida")
    db.add(solicitud)
    db.flush()
    return {
        "ok": True,
        "data": {"solicitud_id": solicitud.id, "tipo": solicitud.tipo, "estado": solicitud.estado},
        "respuesta": f"Registré tu solicitud de {solicitud.tipo} con el folio {solicitud.id}. "
                     "Te avisaremos cuando cambie de estado.",
    }


def _tool_consultar_solicitud(db: Session, conversation: Conversation, args: dict) -> dict:
    query = db.query(Solicitud).filter(Solicitud.contact_id == conversation.contact_id)
    requested_id = args.get("id")
    if requested_id not in (None, ""):
        query = query.filter(Solicitud.id == int(requested_id))
    items = query.order_by(Solicitud.id.desc()).limit(5).all()
    if not items:
        return {"ok": False, "error": "sin_solicitudes_registradas"}
    detail = "; ".join(f"#{item.id} {item.tipo} ({item.estado})" for item in items)
    return {"ok": True, "data": {"solicitudes": [
        {"id": item.id, "tipo": item.tipo, "estado": item.estado} for item in items]},
        "respuesta": f"Estas son tus solicitudes: {detail}."}


def _tool_consultar_base_conocimiento(db: Session, conversation: Conversation, args: dict) -> dict:
    question = str(args.get("pregunta") or "").strip()
    if not question:
        return {"ok": False, "error": "pregunta_requerida"}
    content, score, document = rag.best_context(db, question)
    if content is None:
        return {"ok": False, "error": "sin_documento_relevante", "data": {"similitud": score}}
    return {"ok": True, "requiere_redaccion": True,
            "data": {"titulo": document.title, "contenido": content, "similitud": score}}


def _tool_registrar_oportunidad(db: Session, conversation: Conversation, args: dict) -> dict:
    note = str(args.get("nota") or "").strip() or "Interés comercial detectado en el chat."
    opportunity = Opportunity(contact_id=conversation.contact_id, note=note[:400], status="nueva")
    db.add(opportunity)
    db.flush()
    return {"ok": True, "data": {"oportunidad_id": opportunity.id},
            "respuesta": "Registré tu interés para que un especialista comercial te contacte."}


TOOLS = {
    "consultar_pedido": _tool_consultar_pedido,
    "actualizar_contacto": _tool_actualizar_contacto,
    "crear_solicitud": _tool_crear_solicitud,
    "consultar_solicitud": _tool_consultar_solicitud,
    "consultar_base_conocimiento": _tool_consultar_base_conocimiento,
    "registrar_oportunidad": _tool_registrar_oportunidad,
}


# ---------- Selección de herramienta ----------
def _fallback_plan(agent: str, text: str, classification: dict) -> dict:
    """Plan determinístico cuando no hay motor de inferencia disponible."""
    intent = classification.get("intent")
    entities = classification.get("entidades") or {}
    if agent == "ejecutor":
        if intent == "consulta_pedido":
            return {"herramienta": "consultar_pedido", "argumentos": {"codigo": entities.get("codigo_pedido") or extract_code(text) or ""}}
        if intent == "actualizar_contacto":
            field_name, value = _extract_contact_change(text)
            return {"herramienta": "actualizar_contacto", "argumentos": {"campo": field_name or "", "valor": value or ""}}
        return {"herramienta": "crear_solicitud", "argumentos": {"tipo": intent or "general", "descripcion": text[:300]}}
    if agent == "ventas":
        return {"herramienta": "registrar_oportunidad", "argumentos": {"nota": text[:300]}}
    return {"herramienta": "consultar_base_conocimiento", "argumentos": {"pregunta": text}}


def _extract_contact_change(text: str) -> tuple[str | None, str | None]:
    lowered = text.lower()
    patterns = {
        "email": r"(?:correo|email)\s*(?:a|:|=)?\s*([\w.\-]+@[\w.\-]+\.[a-z]{2,})",
        "telefono": r"(?:tel[eé]fono|celular|whatsapp)\s*(?:a|:|=)?\s*([+\d][\d\s()\-]{6,})",
        "empresa": r"(?:empresa|compa[ñn][ií]a)\s*(?:a|:|=)?\s*([A-Za-zÁÉÍÓÚáéíóú0-9 .&]{3,50})",
    }
    for field_name, pattern in patterns.items():
        match = re.search(pattern, lowered)
        if match:
            return field_name, match.group(1).strip()
    return None, None


def _select_tool(agent: str, text: str, classification: dict, contact: Contact,
                 history: list[dict]) -> tuple[dict, str]:
    if settings.uses_agent_model:
        try:
            tools_description = "\n".join(
                f"- {name}: {TOOL_SPECS[name]['descripcion']} Argumentos: {TOOL_SPECS[name]['argumentos']}"
                for name in AGENT_TOOLS[agent]
            )
            system = SELECT_SYSTEM.format(rol=AGENT_ROLES[agent], herramientas=tools_description)
            context = [
                f"Cliente: {contact.name} ({contact.company or 'sin empresa'})",
                f"Correo: {contact.email or 'no registrado'}",
                f"Intención clasificada: {classification.get('intent')} ({classification.get('tipo_solicitud')})",
                f"Entidades detectadas: {classification.get('entidades') or {}}",
            ]
            if history:
                context.append("Historial reciente: " + " | ".join(
                    f"{item.get('sender')}: {item.get('text', '')[:120]}" for item in history[-4:]))
            context.append(f"Mensaje del cliente: {text}")
            data = complete_json(system, "\n".join(context))
            tool = str(data.get("herramienta", "ninguna"))
            if tool == "ninguna" or tool in AGENT_TOOLS[agent]:
                args = data.get("argumentos") if isinstance(data.get("argumentos"), dict) else {}
                return {"herramienta": tool, "argumentos": args, "razon": str(data.get("razon", ""))[:200]}, settings.jev_engine
        except Exception:
            pass
    plan = _fallback_plan(agent, text, classification)
    plan["razon"] = "plan determinístico"
    return plan, "fallback_heuristico"


def _compose_with_model(text: str, tool_result: dict) -> str | None:
    if not settings.uses_agent_model:
        return None
    try:
        data = complete_json(COMPOSE_SYSTEM, (
            f"Pregunta del cliente: {text}\n"
            f"Información encontrada (fuente: {tool_result['data'].get('titulo')}):\n"
            f"{tool_result['data'].get('contenido')}"
        ))
        answer = str(data.get("respuesta", "")).strip()
        return answer or None
    except Exception:
        return None


def _escalate(agent: str, reason: str, steps: list[dict]) -> AgentResult:
    return AgentResult(
        text="No pude resolver tu solicitud de forma segura. Te estoy derivando con un agente humano.",
        agent=agent, action="escalado", result={"motivo": reason},
        escalate=True, escalation_reason=reason, steps=steps,
    )


def run_agent(db: Session, conversation: Conversation, text: str, classification: dict,
              agent: str, history: list[dict] | None = None) -> AgentResult:
    """Ejecuta el agente indicado y devuelve la respuesta junto con la traza de pasos."""
    contact = db.get(Contact, conversation.contact_id)
    plan, source = _select_tool(agent, text, classification, contact, history or [])
    steps: list[dict] = [{"paso": "seleccion", "fuente": source, **plan}]
    tool_name = plan.get("herramienta", "ninguna")

    if tool_name == "ninguna" or tool_name not in AGENT_TOOLS.get(agent, []):
        return _escalate(agent, "sin_herramienta_apropiada", steps)

    tool_result = TOOLS[tool_name](db, conversation, plan.get("argumentos") or {})
    steps.append({"paso": "ejecucion", "herramienta": tool_name, "resultado": tool_result})
    if not tool_result.get("ok"):
        return _escalate(agent, str(tool_result.get("error", "error_de_herramienta")), steps)

    answer = tool_result.get("respuesta")
    if tool_result.get("requiere_redaccion"):
        answer = _compose_with_model(text, tool_result)
        if answer is None:
            data = tool_result["data"]
            answer = (f"Encontré esta información en nuestra base de conocimiento:\n\n{data['contenido']}\n\n"
                      f"Fuente: {data['titulo']}.")
        steps.append({"paso": "redaccion", "fuente": settings.agent_engine if settings.uses_agent_model else "plantilla"})

    return AgentResult(
        text=answer or "Solicitud atendida.",
        agent=f"agente_{agent}",
        action=tool_name,
        payload={"mensaje": text[:300], "argumentos": plan.get("argumentos") or {}},
        result=tool_result.get("data", {}),
        steps=steps,
    )
