"""Cola de trabajo humano: prioridad, SLA y avisos dentro del propio CRM.

Cuando el orquestador deriva un caso a una persona, no basta con abrir un ticket: el
equipo humano necesita saber **qué atender primero** y **qué se está atrasando**. Este
módulo define:

- la prioridad del caso según la clasificación de JEV,
- el compromiso de respuesta (SLA) que se calcula al abrir el ticket,
- la cola priorizada de tickets (con el SLA infringido al frente),
- los avisos dentro del CRM (`notifications`), que sustituyen a las notificaciones por correo.
"""
from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy.orm import Session

from .config import settings
from .db import Conversation, Notification, Ticket, now

PRIORIDAD_ALTA = "alta"
PRIORIDAD_MEDIA = "media"
PRIORIDAD_BAJA = "baja"
PRIORIDADES = (PRIORIDAD_ALTA, PRIORIDAD_MEDIA, PRIORIDAD_BAJA)
RANGO_PRIORIDAD = {PRIORIDAD_ALTA: 0, PRIORIDAD_MEDIA: 1, PRIORIDAD_BAJA: 2}

# Intenciones que always requieren atención inmediata del equipo humano.
INTENCIONES_CRITICAS = {"queja", "dato_sensible", "solicita_humano"}
INTENCIONES_MEDIAS = {"cancelacion", "cotizacion", "soporte_tecnico", "consulta_pedido"}

STAFF_CHANNEL = 0  # canal del bus de eventos para los avisos al equipo humano


def priority_for(classification: dict | None, priority: str | None = None) -> str:
    """Deriva la prioridad del caso: la del clasificador si la trae, si no la intención."""
    if priority in PRIORIDADES:
        return priority
    intent = str((classification or {}).get("intent") or "")
    if intent in INTENCIONES_CRITICAS:
        return PRIORIDAD_ALTA
    if intent in INTENCIONES_MEDIAS:
        return PRIORIDAD_MEDIA
    return PRIORIDAD_BAJA


def sla_minutes(priority: str) -> int:
    """Minutos de respuesta prometidos según la prioridad."""
    if priority == PRIORIDAD_ALTA:
        return settings.sla_minutes_alta
    if priority == PRIORIDAD_MEDIA:
        return settings.sla_minutes_media
    return settings.sla_minutes_baja


def open_ticket(db: Session, conversation: Conversation, reason: str,
                classification: dict | None = None, priority: str | None = None) -> Ticket:
    """Abre (o reutiliza) el ticket de una conversación con prioridad y SLA."""
    ticket = (
        db.query(Ticket)
        .filter(Ticket.conversation_id == conversation.id, Ticket.status != "resuelto")
        .first()
    )
    if ticket is not None:
        return ticket
    resolved_priority = priority_for(classification, priority)
    ticket = Ticket(
        conversation_id=conversation.id,
        reason=reason,
        status="pendiente",
        priority=resolved_priority,
        sla_due_at=now() + timedelta(minutes=sla_minutes(resolved_priority)),
    )
    db.add(ticket)
    db.flush()
    return ticket


def sla_state(ticket: Ticket, reference: datetime | None = None) -> dict:
    """Estado del SLA de un ticket: qué falta, si se incumplió y cuándo se tomó."""
    reference = reference or now()
    due = ticket.sla_due_at
    remaining_seconds = None
    breached = False
    if due is not None and ticket.status != "resuelto":
        delta = (due - reference).total_seconds()
        remaining_seconds = int(delta)
        # El incumplimiento se calcula con el valor exacto: truncar a segundos
        # convertiría un retraso de milisegundos en "a tiempo".
        breached = delta < 0
    return {
        "prioridad": ticket.priority,
        "sla_due_at": due.isoformat() if due else None,
        "vence_en_segundos": remaining_seconds,
        "infringido": breached,
        "primera_respuesta_at": ticket.first_response_at.isoformat() if ticket.first_response_at else None,
        "cumplido": bool(ticket.first_response_at) and not breached,
    }


def queue(db: Session, only_open: bool = True) -> list[Ticket]:
    """Tickets ordenados por urgencia: SLA incumplido, luego prioridad, luego vencimiento."""
    query = db.query(Ticket)
    if only_open:
        query = query.filter(Ticket.status != "resuelto")
    tickets = query.all()

    def sort_key(ticket: Ticket) -> tuple:
        state = sla_state(ticket)
        return (0 if state["infringido"] else 1,
                RANGO_PRIORIDAD.get(ticket.priority, 9),
                ticket.sla_due_at or datetime.max,
                ticket.id)

    return sorted(tickets, key=sort_key)


def notify(db: Session, title: str, body: str, *, kind: str = "escalado",
           ticket: Ticket | None = None, conversation: Conversation | None = None,
           target_role: str = "supervisor", user_id: int | None = None) -> Notification:
    """Deja un aviso para el equipo humano dentro del CRM."""
    notification = Notification(
        target_role=target_role,
        user_id=user_id,
        conversation_id=ticket.conversation_id if ticket else (conversation.id if conversation else None),
        ticket_id=ticket.id if ticket else None,
        kind=kind,
        title=title[:200],
        body=body[:1000],
    )
    db.add(notification)
    db.flush()
    return notification


def mark_first_response(ticket: Ticket) -> None:
    """Registra la primera respuesta humana del equipo (cierra el SLA en curso)."""
    if ticket.first_response_at is None:
        ticket.first_response_at = now()
