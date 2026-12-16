"""Escalado a humano: prioridad, SLA, cola priorizada y avisos dentro del CRM."""
from __future__ import annotations

from datetime import timedelta

from app import tickets
from app.db import Notification, SessionLocal, Ticket, User, now


def _usuario_supervisor(email: str) -> int:
    with SessionLocal() as db:
        user = db.query(User).filter(User.email == email).first()
        if user is None:
            user = User(email=email, name=email.split("@")[0], role="supervisor",
                        password_hash="x", active=True)
            db.add(user)
            db.commit()
        return user.id


def _ticket(priority: str, conversation_id: int, minutos: int = 60) -> int:
    with SessionLocal() as db:
        ticket = Ticket(conversation_id=conversation_id, reason="prueba", status="pendiente",
                        priority=priority, sla_due_at=now() + timedelta(minutes=minutos))
        db.add(ticket)
        db.commit()
        return ticket.id


def _conversacion() -> int:
    from app.db import Conversation, Contact

    with SessionLocal() as db:
        contact = Contact(name="Cliente SLA", channels=["web"])
        db.add(contact)
        db.flush()
        conversation = Conversation(contact_id=contact.id, channel="web", status="escalada")
        db.add(conversation)
        db.commit()
        return conversation.id


def test_prioridad_segun_intencion():
    assert tickets.priority_for({"intent": "queja"}) == "alta"
    assert tickets.priority_for({"intent": "dato_sensible"}) == "alta"
    assert tickets.priority_for({"intent": "solicita_humano"}) == "alta"
    assert tickets.priority_for({"intent": "consulta_pedido"}) == "media"
    assert tickets.priority_for({"intent": "consulta_general"}) == "baja"
    assert tickets.priority_for({"intent": "queja"}, priority="baja") == "baja"


def test_sla_calcula_vencimiento_segun_prioridad():
    conversation_id = _conversacion()
    with SessionLocal() as db:
        from app.db import Conversation

        conversation = db.get(Conversation, conversation_id)
        ticket = tickets.open_ticket(db, conversation, "queja del cliente", {"intent": "queja"})
        db.commit()
        assert ticket.priority == "alta"
        assert ticket.sla_due_at is not None
        restante = (ticket.sla_due_at - now()).total_seconds() / 60
        assert 0 < restante <= tickets.sla_minutes("alta")


def test_estado_sla_detecta_infringimiento():
    conversation_id = _conversacion()
    ticket_id = _ticket("alta", conversation_id, minutos=-5)
    with SessionLocal() as db:
        ticket = db.get(Ticket, ticket_id)
        estado = tickets.sla_state(ticket)
        assert estado["infringido"] is True
        assert estado["vence_en_segundos"] < 0
        assert estado["prioridad"] == "alta"


def test_cola_prioriza_infringidos_y_prioridad():
    conversation_id = _conversacion()
    vencido = _ticket("baja", conversation_id, minutos=-10)
    alta = _ticket("alta", conversation_id, minutos=120)
    media = _ticket("media", conversation_id, minutos=60)
    with SessionLocal() as db:
        orden = [ticket.id for ticket in tickets.queue(db)]
        assert orden.index(vencido) < orden.index(alta) < orden.index(media)


def test_primera_respuesta_marca_el_sla():
    conversation_id = _conversacion()
    ticket_id = _ticket("media", conversation_id)
    with SessionLocal() as db:
        ticket = db.get(Ticket, ticket_id)
        tickets.mark_first_response(ticket)
        db.commit()
        assert ticket.first_response_at is not None
        estado = tickets.sla_state(ticket)
        assert estado["primera_respuesta_at"] is not None


def test_aviso_para_el_equipo_humano():
    conversation_id = _conversacion()
    ticket_id = _ticket("alta", conversation_id)
    with SessionLocal() as db:
        from app.db import Conversation, Ticket

        ticket = db.get(Ticket, ticket_id)
        conversation = db.get(Conversation, conversation_id)
        aviso = tickets.notify(db, "Caso alta", "requiere atención", ticket=ticket,
                               conversation=conversation)
        db.commit()
        assert aviso.id is not None
        assert aviso.target_role == "supervisor"

    with SessionLocal() as db:
        assert db.query(Notification).filter(Notification.id == aviso.id).first() is not None
