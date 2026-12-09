"""Orquestador: clasifica, decide agente o intervención humana y persiste el resultado."""
from __future__ import annotations

from sqlalchemy.orm import Session

from . import agents
from .config import settings
from .db import ActionLog, Contact, Conversation, Message, Ticket, now
from .llm import classify
from .realtime import manager

HUMAN_INTENTS = {"dato_sensible", "solicita_humano", "queja", "cancelacion"}
AGENT_BY_INTENT = {
    "consulta_pedido": "ejecutor",
    "actualizar_contacto": "ejecutor",
    "cotizacion": "ventas",
}


def open_conversation(db: Session, contact: Contact, channel: str) -> Conversation:
    conversation = (
        db.query(Conversation)
        .filter(Conversation.contact_id == contact.id, Conversation.status != "cerrada")
        .order_by(Conversation.id.desc())
        .first()
    )
    if conversation is None:
        conversation = Conversation(contact_id=contact.id, channel=channel, status="abierta")
        db.add(conversation)
        db.flush()
    return conversation


def open_ticket(db: Session, conversation: Conversation, reason: str) -> Ticket:
    ticket = (
        db.query(Ticket)
        .filter(Ticket.conversation_id == conversation.id, Ticket.status != "resuelto")
        .first()
    )
    if ticket:
        return ticket
    ticket = Ticket(conversation_id=conversation.id, reason=reason, status="pendiente")
    db.add(ticket)
    db.flush()
    return ticket


def _log(db: Session, conversation: Conversation, agent: str, action: str, payload: dict, result: dict,
         message_id: int | None = None) -> None:
    db.add(ActionLog(
        conversation_id=conversation.id,
        message_id=message_id,
        agent=agent,
        action=action,
        payload=payload,
        result=result,
    ))


def _outbound(db: Session, conversation: Conversation, text: str, channel: str, sender: str = "ia") -> Message:
    message = Message(
        conversation_id=conversation.id,
        direction="saliente",
        sender=sender,
        channel=channel,
        text=text,
    )
    db.add(message)
    db.flush()
    return message


async def process_inbound(
    db: Session,
    contact: Contact,
    text: str,
    channel: str,
    external_id: str | None = None,
) -> dict:
    """Procesa un mensaje entrante y devuelve el resultado de la atención."""
    if external_id and db.query(Message.id).filter(Message.external_id == external_id).first():
        return {"duplicate": True, "external_id": external_id}

    classification = classify(text)
    conversation = open_conversation(db, contact, channel)

    inbound = Message(
        conversation_id=conversation.id,
        external_id=external_id,
        direction="entrante",
        sender="cliente",
        channel=channel,
        text=text,
        intent=classification["intent"],
        category=classification["category"],
        priority=classification["priority"],
        confidence=classification["confidence"],
    )
    db.add(inbound)
    db.flush()
    _log(db, conversation, "clasificador", "clasificar_mensaje", {"texto": text[:400]},
         classification, inbound.id)

    must_escalate = classification["escalate"] or classification["intent"] in HUMAN_INTENTS
    route = "intervencion_humana" if must_escalate else AGENT_BY_INTENT.get(
        classification["intent"], "soporte"
    )

    if must_escalate:
        reply_text = (
            "Entiendo tu situación. Un agente humano revisará el caso y te responderá en breve."
        )
        ticket = open_ticket(db, conversation, f"{classification['intent']}: {text[:180]}")
        conversation.status = "escalada"
        conversation.assigned_to = ticket.assignee_id
        reply = _outbound(db, conversation, reply_text, channel)
        _log(db, conversation, "orquestador", "derivar_a_humano",
             {"intencion": classification["intent"], "confianza": classification["confidence"]},
             {"ticket_id": ticket.id, "motivo": classification["intent"]}, inbound.id)
        db.commit()
        await manager.publish(conversation.id, {
            "type": "escalado",
            "ticket_id": ticket.id,
            "conversation_id": conversation.id,
            "reply": {"id": reply.id, "text": reply.text, "sender": "ia"},
        })
        return {
            "duplicate": False,
            "conversation_id": conversation.id,
            "message_id": inbound.id, "reply_id": reply.id,
            "classification": classification,
            "route": route,
            "escalated": True,
            "ticket_id": ticket.id,
            "reply": reply.text,
        }

    if route == "ejecutor":
        result = agents.run_executor(db, conversation, text, classification["intent"])
    elif route == "ventas":
        result = agents.run_sales(db, conversation, text)
    else:
        result = agents.run_support(db, conversation, text, classification["category"])

    _log(db, conversation, result.agent, result.action, result.payload, result.result, inbound.id)

    if result.escalate:
        ticket = open_ticket(db, conversation, f"{result.agent}: {result.escalation_reason}")
        conversation.status = "escalada"
        conversation.assigned_to = ticket.assignee_id
        reply = _outbound(db, conversation, result.text, channel)
        db.commit()
        await manager.publish(conversation.id, {
            "type": "escalado",
            "ticket_id": ticket.id,
            "conversation_id": conversation.id,
            "reply": {"id": reply.id, "text": reply.text, "sender": "ia"},
        })
        return {
            "duplicate": False,
            "conversation_id": conversation.id,
            "message_id": inbound.id, "reply_id": reply.id,
            "classification": classification,
            "route": "intervencion_humana",
            "escalated": True,
            "ticket_id": ticket.id,
            "reply": reply.text,
        }

    conversation.status = "abierta"
    conversation.updated_at = now()
    reply = _outbound(db, conversation, result.text, channel)
    db.commit()
    await manager.publish(conversation.id, {
        "type": "mensaje",
        "conversation_id": conversation.id,
        "reply": {"id": reply.id, "text": reply.text, "sender": "ia"},
    })
    return {
        "duplicate": False,
        "conversation_id": conversation.id,
            "message_id": inbound.id, "reply_id": reply.id,
        "classification": classification,
        "route": route,
        "escalated": False,
        "reply": reply.text,
    }
