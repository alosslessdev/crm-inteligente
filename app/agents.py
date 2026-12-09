"""Agentes ejecutores. Cada agente devuelve una respuesta y la acción auditada."""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from sqlalchemy.orm import Session

from . import rag
from .db import Contact, Conversation, Opportunity, Order
from .llm import extract_code, normalize


@dataclass
class AgentResult:
    text: str
    agent: str
    action: str
    payload: dict = field(default_factory=dict)
    result: dict = field(default_factory=dict)
    escalate: bool = False
    escalation_reason: str = ""


def _escalate(agent: str, reason: str) -> AgentResult:
    return AgentResult(
        text="No pude resolver tu solicitud de forma segura. Te estoy derivando con un agente humano.",
        agent=agent,
        action="escalado",
        result={"motivo": reason},
        escalate=True,
        escalation_reason=reason,
    )


def run_support(db: Session, conversation: Conversation, text: str, category: str | None) -> AgentResult:
    context, score, document = rag.best_context(db, text, category="soporte")
    if context is None:
        return _escalate("agente_soporte", "sin_documento_relevante_en_base_de_conocimiento")
    answer = (
        f"Encontré esta información en nuestra base de conocimiento:\n\n{context}\n\n"
        f"Fuente: {document.title if document else 'documentación interna'}. "
        "¿Te sirve esta respuesta?"
    )
    return AgentResult(
        text=answer,
        agent="agente_soporte",
        action="consulta_base_conocimiento",
        payload={"consulta": text, "documento_id": document.id if document else None},
        result={"similitud": score, "fuente": document.title if document else None},
    )


def run_sales(db: Session, conversation: Conversation, text: str) -> AgentResult:
    context, score, document = rag.best_context(db, text, category="ventas")
    if context is None:
        return _escalate("agente_ventas", "sin_informacion_comercial_relevante")
    opportunity = Opportunity(
        contact_id=conversation.contact_id,
        note=f"Interés detectado a partir del mensaje: {text[:220]}",
        status="nueva",
    )
    db.add(opportunity)
    db.flush()
    return AgentResult(
        text=(
            f"Gracias por tu interés. Te comparto la información disponible:\n\n{context}\n\n"
            f"Fuente: {document.title if document else 'documentación interna'}. "
            "Si quieres, un especialista comercial puede contactarte para una demo."
        ),
        agent="agente_ventas",
        action="registrar_oportunidad",
        payload={"consulta": text, "documento_id": document.id if document else None},
        result={"oportunidad_id": opportunity.id, "similitud": score},
    )


def run_executor(db: Session, conversation: Conversation, text: str, intent: str) -> AgentResult:
    if intent == "consulta_pedido":
        code = extract_code(text)
        if not code:
            return _escalate("agente_ejecutor", "codigo_de_pedido_no_encontrado")
        order = db.query(Order).filter(Order.code == code).first()
        if order is None or order.contact_id != conversation.contact_id:
            return _escalate("agente_ejecutor", "pedido_no_encontrado_para_el_contacto")
        return AgentResult(
            text=(
                f"Pedido {order.code}: {order.product}. Estado actual: {order.status}. "
                f"Total: {order.total:.2f}."
            ),
            agent="agente_ejecutor",
            action="consultar_pedido",
            payload={"codigo": code},
            result={"pedido_id": order.id, "estado": order.status},
        )

    if intent == "actualizar_contacto":
        clean = normalize(text)
        contact = db.get(Contact, conversation.contact_id)
        changes: dict[str, str] = {}
        patterns = {
            "email": r"(?:correo|email)\s*(?:a|:|=)?\s*([\w.\-]+@[\w.\-]+\.[a-z]{2,})",
            "phone": r"(?:telefono|teléfono|celular|whatsapp)\s*(?:a|:|=)?\s*([+\d][\d\s()\-]{6,})",
            "company": r"(?:empresa|compania)\s*(?:a|:|=)?\s*([A-Za-zÁÉÍÓÚáéíóú0-9 .&]{3,50})",
        }
        for field_name, pattern in patterns.items():
            match = re.search(pattern, clean)
            if match:
                changes[field_name] = match.group(1).strip()
        if not changes:
            return _escalate("agente_ejecutor", "no_se_pudo_extraer_el_campo_a_actualizar")
        for field_name, value in changes.items():
            setattr(contact, field_name, value)
        db.flush()
        return AgentResult(
            text=f"Actualicé tus datos: {', '.join(f'{key} = {value}' for key, value in changes.items())}.",
            agent="agente_ejecutor",
            action="actualizar_contacto",
            payload={"detectado_desde": text[:200]},
            result={"cambios": changes},
        )

    return _escalate("agente_ejecutor", f"intencion_no_soportada:{intent}")
