"""Orquestador: clasifica con JEV, decide agente o intervención humana y entrega la respuesta."""
from __future__ import annotations

import time

from sqlalchemy.orm import Session

from . import agents, channels, tickets
from .db import ActionLog, Contact, Conversation, Message, Ticket, now
from .jev import classify
from .events import bus

AGENT_NAMES = ("ejecutor", "soporte", "ventas")


def open_conversation(db: Session, contact: Contact, channel: str) -> Conversation:
    conversation = (
        db.query(Conversation)
        .filter(Conversation.contact_id == contact.id,
                Conversation.channel == channel,
                Conversation.status != "cerrada")
        .order_by(Conversation.id.desc())
        .first()
    )
    if conversation is None:
        conversation = Conversation(contact_id=contact.id, channel=channel, status="abierta")
        db.add(conversation)
        db.flush()
    return conversation


def open_ticket(db: Session, conversation: Conversation, reason: str,
                classification: dict | None = None, priority: str | None = None) -> Ticket:
    """Abre el ticket de una conversación con prioridad y SLA (ver `app/tickets.py`)."""
    return tickets.open_ticket(db, conversation, reason, classification, priority)


def notify_staff(db: Session, ticket: Ticket, conversation: Conversation) -> dict:
    """Deja el aviso dentro del CRM para el equipo humano (lo recibe la bandeja del supervisor)."""
    notification = tickets.notify(
        db,
        title=f"Caso {ticket.priority} · {conversation.contact.name}",
        body=(f"{conversation.channel.upper()} · {ticket.reason}\n"
              f"Prioridad {ticket.priority} · vence "
              f"{ticket.sla_due_at.isoformat() if ticket.sla_due_at else 's/d'}"),
        kind="escalado",
        ticket=ticket,
        conversation=conversation,
        target_role="supervisor",
    )
    return {
        "id": notification.id,
        "titulo": notification.title,
        "prioridad": ticket.priority,
        "ticket_id": ticket.id,
        "conversation_id": conversation.id,
    }


def _log(db: Session, conversation: Conversation, agent: str, action: str, payload: dict,
         result: dict, message_id: int | None = None) -> None:
    db.add(ActionLog(
        conversation_id=conversation.id, message_id=message_id, agent=agent,
        action=action, payload=payload, result=result,
    ))


def _outbound(db: Session, conversation: Conversation, text: str, channel: str,
              sender: str = "ia") -> Message:
    message = Message(
        conversation_id=conversation.id, direction="saliente", sender=sender,
        channel=channel, text=text,
    )
    db.add(message)
    db.flush()
    return message


def _history(db: Session, conversation_id: int, limit: int = 6) -> list[dict]:
    rows = (
        db.query(Message).filter(Message.conversation_id == conversation_id)
        .order_by(Message.id.desc()).limit(limit).all()
    )
    return [{"sender": row.sender, "text": row.text} for row in reversed(rows)]


def _contact_payload(contact: Contact) -> dict:
    return {"name": contact.name, "email": contact.email, "phone": contact.phone,
            "whatsapp": contact.whatsapp}


def delivery_context(db: Session, conversation: Conversation) -> dict:
    """Datos para responder en el mismo hilo (correo) o el mismo canal."""
    last_inbound = (
        db.query(Message).filter(Message.conversation_id == conversation.id,
                                 Message.direction == "entrante")
        .order_by(Message.id.desc()).first()
    )
    last_outbound = (
        db.query(Message).filter(Message.conversation_id == conversation.id,
                                 Message.direction == "saliente")
        .order_by(Message.id.desc()).first()
    )
    in_reply_to = ""
    thread_id = ""
    subject = ""
    if last_inbound is not None:
        in_reply_to = last_inbound.provider_message_id or ""
        thread_id = last_inbound.thread_id or ""
        subject = last_inbound.subject or ""
    if last_outbound is not None:
        in_reply_to = last_outbound.provider_message_id or in_reply_to
        thread_id = last_outbound.thread_id or thread_id
    return {"in_reply_to": in_reply_to, "thread_id": thread_id, "subject": subject}


def _deliver(db: Session, conversation: Conversation, contact: Contact, message: Message) -> dict:
    """Entrega la respuesta por el canal; el chat web se entrega por WebSocket."""
    if conversation.channel == "web":
        return {"enviado": True, "detalle": "entregado por WebSocket"}
    delivery = channels.deliver(conversation.channel, _contact_payload(contact), message.text,
                                delivery_context(db, conversation))
    _log(db, conversation, "canal", "enviar_respuesta",
         {"canal": conversation.channel, "mensaje_id": message.id},
         {"enviado": delivery.sent, "detalle": delivery.detail}, message.id)
    return {"enviado": delivery.sent, "detalle": delivery.detail}


async def _publish(conversation: Conversation, message: Message, event_type: str,
                   ticket_id: int | None = None) -> None:
    payload = {
        "type": event_type,
        "conversation_id": conversation.id,
        "reply": {"id": message.id, "text": message.text, "sender": message.sender},
    }
    if ticket_id is not None:
        payload["ticket_id"] = ticket_id
    await bus.publish(conversation.id, payload)


async def process_inbound(db: Session, contact: Contact, text: str, channel: str,
                          external_id: str | None = None,
                          conversation: Conversation | None = None,
                          provider_message_id: str = "", thread_id: str = "",
                          subject: str = "") -> dict:
    """Procesa un mensaje entrante y devuelve el resultado de la atención."""
    if external_id and db.query(Message.id).filter(Message.external_id == external_id).first():
        return {"duplicate": True, "external_id": external_id}

    conversation = conversation or open_conversation(db, contact, channel)
    history = _history(db, conversation.id)
    started_at = time.perf_counter()
    classification = classify(text, channel=channel, contact_name=contact.name, history=history)
    classification_ms = round((time.perf_counter() - started_at) * 1000)

    inbound = Message(
        conversation_id=conversation.id, external_id=external_id, direction="entrante",
        sender="cliente", channel=channel, text=text,
        intent=classification["intent"], category=classification["category"],
        priority=classification["priority"], confidence=classification["confidence"],
        provider_message_id=provider_message_id or None,
        thread_id=thread_id or None,
        subject=subject or None,
    )
    db.add(inbound)
    db.flush()
    _log(db, conversation, "jev", "clasificar_mensaje", {"texto": text[:400]},
         {**classification, "duracion_ms": classification_ms}, inbound.id)

    if classification.get("tipo_solicitud") == "no_consulta":
        # No es una consulta ni un reclamo (spam, publicidad, phishing, avisos): se registra
        # para trazabilidad pero no se responde ni se escala a un humano.
        if not history:
            conversation.status = "cerrada"
        conversation.updated_at = now()
        _log(db, conversation, "orquestador", "omitir_no_consulta",
             {"intencion": classification["intent"],
              "tipo_solicitud": classification.get("tipo_solicitud"),
              "confianza": classification["confidence"],
              "fuente": classification.get("source")},
             {"respondido": False, "motivo": "no es consulta ni reclamo"}, inbound.id)
        db.commit()
        return {
            "duplicate": False, "conversation_id": conversation.id,
            "message_id": inbound.id, "reply_id": None,
            "classification": classification, "route": "sin_respuesta",
            "escalated": False, "reply": None,
            "delivery": {"enviado": False, "detalle": "no_consulta: no se responde"},
        }

    if classification["escalate"]:
        ticket = open_ticket(db, conversation, f"{classification['intent']}: {text[:180]}",
                             classification)
        conversation.status = "escalada"
        conversation.assigned_to = ticket.assignee_id
        reply = _outbound(
            db, conversation,
            "Entiendo tu situación. Un agente humano revisará el caso y te responderá en breve.",
            channel,
        )
        aviso = notify_staff(db, ticket, conversation)
        _log(db, conversation, "orquestador", "derivar_a_humano",
             {"intencion": classification["intent"], "confianza": classification["confidence"],
              "fuente": classification.get("source")},
             {"ticket_id": ticket.id, "motivo": classification["intent"],
              "prioridad": ticket.priority, "sla": tickets.sla_state(ticket),
              "aviso_id": aviso["id"]}, inbound.id)
        db.commit()
        delivery = _deliver(db, conversation, contact, reply)
        db.commit()
        await _publish(conversation, reply, "escalado", ticket.id)
        await bus.publish(tickets.STAFF_CHANNEL, {"type": "notificacion", **aviso})
        return {
            "duplicate": False, "conversation_id": conversation.id,
            "message_id": inbound.id, "reply_id": reply.id,
            "classification": classification, "route": "intervencion_humana",
            "escalated": True, "ticket_id": ticket.id, "reply": reply.text, "delivery": delivery,
            "prioridad": ticket.priority, "sla": tickets.sla_state(ticket),
        }

    agent = classification.get("agente_sugerido")
    if agent not in AGENT_NAMES:
        agent = "soporte"
    result = agents.run_agent(db, conversation, text, classification, agent, history)
    for step in result.steps:
        _log(db, conversation, result.agent, step.get("paso", "paso"),
             {key: value for key, value in step.items() if key not in {"paso", "resultado"}},
             step.get("resultado", {}), inbound.id)

    if result.escalate:
        ticket = open_ticket(db, conversation, f"{result.agent}: {result.escalation_reason}",
                             classification)
        conversation.status = "escalada"
        conversation.assigned_to = ticket.assignee_id
        reply = _outbound(db, conversation, result.text, channel)
        aviso = notify_staff(db, ticket, conversation)
        _log(db, conversation, "orquestador", "escalado_agente",
             {"agente": result.agent, "motivo": result.escalation_reason},
             {"ticket_id": ticket.id, "prioridad": ticket.priority,
              "sla": tickets.sla_state(ticket), "aviso_id": aviso["id"]}, inbound.id)
        db.commit()
        delivery = _deliver(db, conversation, contact, reply)
        db.commit()
        await _publish(conversation, reply, "escalado", ticket.id)
        await bus.publish(tickets.STAFF_CHANNEL, {"type": "notificacion", **aviso})
        return {
            "duplicate": False, "conversation_id": conversation.id,
            "message_id": inbound.id, "reply_id": reply.id,
            "classification": classification, "route": "intervencion_humana",
            "escalated": True, "ticket_id": ticket.id, "reply": reply.text,
            "steps": result.steps, "delivery": delivery,
            "prioridad": ticket.priority, "sla": tickets.sla_state(ticket),
        }

    conversation.status = "abierta"
    conversation.updated_at = now()
    reply = _outbound(db, conversation, result.text, channel)
    db.commit()
    delivery = _deliver(db, conversation, contact, reply)
    db.commit()
    await _publish(conversation, reply, "mensaje")
    return {
        "duplicate": False, "conversation_id": conversation.id,
        "message_id": inbound.id, "reply_id": reply.id,
        "classification": classification, "route": agent, "agent": result.agent,
        "action": result.action, "escalated": False, "reply": reply.text,
        "steps": result.steps, "delivery": delivery,
    }
