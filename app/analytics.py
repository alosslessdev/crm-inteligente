"""Métricas de negocio derivadas de las interacciones del CRM."""
from __future__ import annotations

from datetime import timedelta

from sqlalchemy import case, func
from sqlalchemy.orm import Session

from .db import ActionLog, Contact, Conversation, Message, Ticket, now


def _count(db: Session, *conditions) -> int:
    return int(db.query(func.count(Message.id)).filter(*conditions).scalar() or 0)


def summary(db: Session) -> dict:
    total_contacts = int(db.query(func.count(Contact.id)).scalar() or 0)
    total_conversations = int(db.query(func.count(Conversation.id)).scalar() or 0)
    escalated = int(
        db.query(func.count(Conversation.id)).filter(Conversation.status == "escalada").scalar() or 0
    )
    closed = int(
        db.query(func.count(Conversation.id)).filter(Conversation.status == "cerrada").scalar() or 0
    )
    inbound = _count(db, Message.direction == "entrante")
    ai_replies = _count(db, Message.direction == "saliente", Message.sender == "ia")
    human_replies = _count(db, Message.direction == "saliente", Message.sender == "humano")

    first_response_minutes: list[float] = []
    conversations = db.query(Conversation).all()
    for conversation in conversations:
        first_in = (
            db.query(func.min(Message.created_at))
            .filter(Message.conversation_id == conversation.id, Message.direction == "entrante")
            .scalar()
        )
        first_out = (
            db.query(func.min(Message.created_at))
            .filter(
                Message.conversation_id == conversation.id,
                Message.direction == "saliente",
                Message.created_at >= first_in,
            )
            .scalar()
            if first_in
            else None
        )
        if first_in and first_out:
            first_response_minutes.append((first_out - first_in).total_seconds() / 60)

    avg_response = round(sum(first_response_minutes) / len(first_response_minutes), 1) if first_response_minutes else 0.0
    csat_rows = (
        db.query(func.avg(Conversation.satisfaction))
        .filter(Conversation.satisfaction.isnot(None))
        .scalar()
    )
    ai_resolved = int(
        db.query(func.count(Conversation.id))
        .filter(Conversation.status != "escalada", Conversation.id.in_(
            db.query(Message.conversation_id).filter(Message.sender == "ia")
        ))
        .scalar() or 0
    )

    start = (now() - timedelta(days=6)).replace(hour=0, minute=0, second=0, microsecond=0)
    daily_rows = (
        db.query(
            func.date(Message.created_at).label("day"),
            func.sum(case((Message.direction == "entrante", 1), else_=0)).label("entrantes"),
            func.sum(case((Message.direction == "saliente", 1), else_=0)).label("salientes"),
        )
        .filter(Message.created_at >= start)
        .group_by(func.date(Message.created_at))
        .order_by(func.date(Message.created_at))
        .all()
    )
    daily = [
        {"day": str(row.day), "entrantes": int(row.entrantes or 0), "salientes": int(row.salientes or 0)}
        for row in daily_rows
    ]

    channel_rows = (
        db.query(Message.channel, func.count(Message.id))
        .filter(Message.direction == "entrante")
        .group_by(Message.channel)
        .all()
    )
    intent_rows = (
        db.query(Message.intent, func.count(Message.id))
        .filter(Message.direction == "entrante", Message.intent.isnot(None))
        .group_by(Message.intent)
        .all()
    )
    action_rows = (
        db.query(ActionLog.agent, ActionLog.action, func.count(ActionLog.id))
        .group_by(ActionLog.agent, ActionLog.action)
        .order_by(func.count(ActionLog.id).desc())
        .limit(8)
        .all()
    )
    ticket_rows = (
        db.query(Ticket.status, func.count(Ticket.id)).group_by(Ticket.status).all()
    )
    classification_rows = db.query(ActionLog.result).filter(
        ActionLog.action == "clasificar_mensaje").all()
    latencies = [
        row[0].get("duracion_ms")
        for row in classification_rows
        if isinstance(row[0], dict) and isinstance(row[0].get("duracion_ms"), (int, float))
    ]
    avg_classification = round(sum(latencies) / len(latencies)) if latencies else 0

    return {
        "kpis": [
            {"label": "Contactos", "value": total_contacts, "hint": "directorio centralizado"},
            {"label": "Conversaciones", "value": total_conversations, "hint": f"{closed} cerradas"},
            {"label": "Mensajes entrantes", "value": inbound, "hint": f"{ai_replies} respondidos por IA"},
            {"label": "1ª respuesta", "value": avg_response, "unit": "min", "hint": "promedio"},
            {"label": "Clasificación JEV", "value": avg_classification, "unit": "ms", "hint": "media por mensaje"},
            {"label": "Resueltos por IA", "value": f"{round(100 * ai_resolved / total_conversations) if total_conversations else 0}%", "hint": "sin intervención"},
            {"label": "Escalados", "value": f"{round(100 * escalated / total_conversations) if total_conversations else 0}%", "hint": f"{escalated} casos con humano"},
            {"label": "CSAT", "value": round(float(csat_rows), 1) if csat_rows else 0, "unit": "/5", "hint": f"{human_replies} respuestas humanas"},
        ],
        "series": {
            "mensajes_diarios": daily,
            "canales": [{"label": row[0], "value": row[1]} for row in channel_rows],
            "intenciones": [{"label": row[0], "value": row[1]} for row in intent_rows],
            "acciones": [{"label": f"{row[0]}.{row[1]}", "value": row[2]} for row in action_rows],
            "tickets": [{"label": row[0], "value": row[1]} for row in ticket_rows],
        },
    }
