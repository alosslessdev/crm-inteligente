"""API del CRM inteligente: gateway REST, canales, bandeja humana y dashboards."""
from __future__ import annotations

from contextlib import asynccontextmanager
import json
from typing import Any

from fastapi import Body, Depends, FastAPI, Header, HTTPException, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from . import analytics, bootstrap, channels, identity, jev, rag, tickets
from .config import settings
from .db import (ActionLog, ChannelState, Contact, Conversation, KnowledgeDoc, Message, Notification,
                 Order, SessionLocal, Solicitud, Ticket, User, get_db, now, uses_pgvector)
from .embeddings import embeddings
from .events import bus
from .llm_provider import engine_status
from .orchestrator import delivery_context, open_conversation, process_inbound
from .queue import queue
from .realtime import manager
from .security import create_token, current_user, decode_token, hash_password, require_roles, verify_password


def _bind_channel_state() -> None:
    """Conecta el estado de los canales (p. ej. el último historyId de Gmail) con la base."""

    def reader(channel: str, key: str) -> str:
        with SessionLocal() as db:
            row = db.query(ChannelState).filter(
                ChannelState.channel == channel, ChannelState.key == key).first()
            return row.value if row else ""

    def writer(channel: str, key: str, value: str) -> None:
        with SessionLocal() as db:
            row = db.query(ChannelState).filter(
                ChannelState.channel == channel, ChannelState.key == key).first()
            if row is None:
                db.add(ChannelState(channel=channel, key=key, value=value))
            else:
                row.value = value
                row.updated_at = now()
            db.commit()

    channels.bind_state_store(reader, writer)


@asynccontextmanager
async def lifespan(_: FastAPI):
    bootstrap.initialize_app()
    _bind_channel_state()
    queue.connect()
    bus.connect()
    bus.start_subscriber()
    try:
        yield
    finally:
        await bus.stop_subscriber()


app = FastAPI(title="CRM Inteligente", version="1.0.0", lifespan=lifespan)
app.mount("/web", StaticFiles(directory=settings.root / "web"), name="web")


# ---------- Esquemas ----------
class LoginIn(BaseModel):
    email: str
    password: str


class ContactIn(BaseModel):
    name: str
    company: str = ""
    email: str = ""
    phone: str = ""
    whatsapp: str = ""
    channels: list[str] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)
    notes: str = ""


class ChatIn(BaseModel):
    text: str
    name: str = ""
    email: str = ""
    contact_id: int | None = None
    channel: str = "web"
    conversation_id: int | None = None


class ReplyIn(BaseModel):
    text: str


class ResolveIn(BaseModel):
    satisfaction: int | None = Field(default=None, ge=1, le=5)


class KnowledgeIn(BaseModel):
    title: str
    content: str
    category: str = "general"
    source: str = "manual"


class RatingIn(BaseModel):
    satisfaction: int = Field(ge=1, le=5)


# ---------- Helpers ----------
def user_public(user: User) -> dict:
    return {"id": user.id, "email": user.email, "name": user.name, "role": user.role}


def message_public(message: Message) -> dict:
    return {
        "id": message.id, "direction": message.direction, "sender": message.sender,
        "channel": message.channel, "text": message.text, "intent": message.intent,
        "category": message.category, "priority": message.priority,
        "confidence": message.confidence, "created_at": message.created_at.isoformat(),
    }


def conversation_public(conversation: Conversation) -> dict:
    return {
        "id": conversation.id, "contact_id": conversation.contact_id,
        "contact_name": conversation.contact.name, "channel": conversation.channel,
        "status": conversation.status, "satisfaction": conversation.satisfaction,
        "created_at": conversation.created_at.isoformat(),
        "updated_at": conversation.updated_at.isoformat(),
    }


def find_or_create_contact(db: Session, payload: dict) -> Contact:
    """Identifica al cliente por sus detalles (correo, WhatsApp, teléfono, nombre).

    Un cliente que escribe por varios canales es **el mismo contacto**: si el mensaje trae
    detalles que encajan con una ficha existente (ver `app/identity.py`), se reutiliza esa
    ficha y se completan los canales que falten, en vez de duplicar al cliente.
    """
    match = identity.resolve(db, payload)
    if match.mode == "detalles":
        return identity.merge_details(db, match.contact, payload, match)
    if match.mode == "identificador":
        channel = str(payload.get("channel") or "web")
        channels = list(match.contact.channels or [])
        if channel not in channels:
            match.contact.channels = [*channels, channel]
        db.flush()
        return match.contact
    return match.contact


def _deliver_human(db: Session, conversation: Conversation, message: Message) -> dict:
    """Entrega la respuesta de un humano por el canal; el chat web se entrega por WebSocket."""
    if conversation.channel == "web":
        return {"enviado": True, "detalle": "entregado por WebSocket"}
    contact = conversation.contact
    delivery = channels.deliver(conversation.channel, {
        "name": contact.name, "email": contact.email,
        "phone": contact.phone, "whatsapp": contact.whatsapp,
    }, message.text, delivery_context(db, conversation))
    db.add(ActionLog(conversation_id=conversation.id, message_id=message.id, agent="canal",
                     action="enviar_respuesta", payload={"canal": conversation.channel},
                     result={"enviado": delivery.sent, "detalle": delivery.detail}))
    return {"enviado": delivery.sent, "detalle": delivery.detail}


def conversation_access(conversation_id: int, ticket: str | None = None,
                       authorization: str | None = Header(default=None)) -> None:
    """Permite abrir el historial con sesión de agente o con ticket de invitado del chat."""
    if authorization:
        payload = decode_token(authorization.split(" ", 1)[1])
        if payload.get("kind") == "user":
            return
    if ticket:
        payload = decode_token(ticket)
        if payload.get("kind") == "guest" and payload.get("conversation_id") == conversation_id:
            return
    raise HTTPException(status_code=401, detail="No autorizado para ver esta conversación")

# ---------- Aplicación y autenticación ----------
@app.get("/", include_in_schema=False)
def index() -> FileResponse:
    return FileResponse(settings.root / "web" / "index.html")


@app.get("/api/health")
def health() -> dict:
    return {
        "status": "ok",
        "jev": engine_status(),
        "canales": sorted(channels.ADAPTERS),
        "whatsapp": {
            "proveedor": settings.whatsapp_provider,
            "bridge": settings.whatsapp_bridge_url if settings.whatsapp_provider == "baileys" else None,
        },
        "cola": queue.stats(),
        "vectores": {"pgvector": uses_pgvector(), "dimension": settings.vector_dim,
                     "embeddings": embeddings.backend_name()},
    }


@app.get("/api/queue/status")
def queue_status(_: User = Depends(current_user)) -> dict:
    return queue.stats()


@app.post("/api/auth/login")
def login(payload: LoginIn, db: Session = Depends(get_db)) -> dict:
    user = db.query(User).filter(User.email == payload.email.lower()).first()
    if user is None or not verify_password(payload.password, user.password_hash):
        raise HTTPException(status_code=401, detail="Credenciales incorrectas")
    return {
        "token": create_token({"sub": user.id, "kind": "user", "role": user.role}),
        "user": user_public(user),
    }


@app.get("/api/me")
def me(user: User = Depends(current_user)) -> dict:
    return user_public(user)


@app.post("/api/users", status_code=201)
def create_user(payload: LoginIn, role: str = "agente",
                db: Session = Depends(get_db), _: User = Depends(require_roles("admin"))) -> dict:
    if db.query(User).filter(User.email == payload.email.lower()).first():
        raise HTTPException(status_code=409, detail="El correo ya está registrado")
    user = User(email=payload.email.lower(), name=payload.email.split("@")[0],
                role=role, password_hash=hash_password(payload.password))
    db.add(user)
    db.commit()
    return user_public(user)


# ---------- Chat del cliente y canales ----------
@app.post("/api/chat")
async def chat(payload: ChatIn, db: Session = Depends(get_db)) -> dict:
    if not payload.text.strip():
        raise HTTPException(status_code=400, detail="El mensaje no puede estar vacío")
    conversation = None
    if payload.conversation_id:
        conversation = db.get(Conversation, payload.conversation_id)
        if conversation is None:
            raise HTTPException(status_code=404, detail="Conversación no encontrada")
        contact = db.get(Contact, conversation.contact_id)
        channel = conversation.channel
    else:
        channel = payload.channel
        if payload.contact_id is not None:
            contact = db.get(Contact, payload.contact_id)
            if contact is None:
                raise HTTPException(status_code=404, detail="Contacto no encontrado")
            contact_channels = list(contact.channels or [])
            if channel not in contact_channels:
                contact.channels = [*contact_channels, channel]
                db.flush()
        else:
            contact = find_or_create_contact(db, {
                "name": payload.name, "email": payload.email, "channel": payload.channel
            })

    if queue.enabled:
        conversation = conversation or open_conversation(db, contact, channel)
        db.commit()
        queue.enqueue({
            "conversation_id": conversation.id, "contact_id": contact.id,
            "text": payload.text.strip(), "channel": channel,
        })
        return {
            "queued": True,
            "conversation_id": conversation.id,
            "ws_ticket": create_token({"kind": "guest", "conversation_id": conversation.id}),
        }

    result = await process_inbound(db, contact, payload.text.strip(), channel)
    result["ws_ticket"] = create_token({"kind": "guest", "conversation_id": result["conversation_id"]})
    return result


@app.get("/api/channels/{channel}/webhook")
def verify_channel_webhook(channel: str, request: Request) -> PlainTextResponse:
    """Verificación de webhook del proveedor (p. ej. hub.challenge de WhatsApp)."""
    challenge = channels.get_adapter(channel).verify(dict(request.query_params))
    if challenge is None:
        raise HTTPException(status_code=403, detail="Verificación de webhook rechazada")
    return PlainTextResponse(challenge)


@app.post("/api/channels/{channel}/webhook")
async def channel_webhook(
    channel: str,
    payload: dict[str, Any] = Body(...),
    db: Session = Depends(get_db),
    x_webhook_token: str | None = Header(default=None, alias="X-Webhook-Token"),
) -> dict:
    """Recibe mensajes de un canal externo. El adaptador normaliza el payload del proveedor."""
    if settings.webhook_token and x_webhook_token != settings.webhook_token:
        raise HTTPException(status_code=401, detail="Token de canal inválido")
    adapter = channels.get_adapter(channel)
    inbound_messages = adapter.parse(payload)
    resultados: list[dict] = []
    for item in inbound_messages:
        contact_payload = dict(item.contact)
        contact_payload.setdefault("channel", channel)
        contact = find_or_create_contact(db, contact_payload)
        if queue.enabled:
            conversation = open_conversation(db, contact, channel)
            db.commit()
            queue.enqueue({
                "conversation_id": conversation.id, "contact_id": contact.id,
                "text": item.text, "channel": channel, "external_id": item.external_id,
                "provider_message_id": item.provider_message_id,
                "thread_id": item.thread_id, "subject": item.subject,
            })
            resultados.append({"queued": True, "conversation_id": conversation.id,
                               "external_id": item.external_id})
        else:
            resultados.append(await process_inbound(
                db, contact, item.text, channel, item.external_id,
                provider_message_id=item.provider_message_id,
                thread_id=item.thread_id, subject=item.subject))
    return {"proveedor": adapter.provider, "total": len(resultados), "resultados": resultados}


@app.post("/api/conversations/{conversation_id}/rating")
def rate_conversation(conversation_id: int, payload: RatingIn, db: Session = Depends(get_db)) -> dict:
    conversation = db.get(Conversation, conversation_id)
    if conversation is None:
        raise HTTPException(status_code=404, detail="Conversación no encontrada")
    conversation.satisfaction = payload.satisfaction
    db.commit()
    return {"ok": True, "satisfaction": payload.satisfaction}


# ---------- Contactos y conversaciones ----------
@app.get("/api/contacts")
def list_contacts(q: str = "", db: Session = Depends(get_db),
                  _: User = Depends(current_user)) -> list[dict]:
    contacts = db.query(Contact).order_by(Contact.id).all()
    if q:
        needle = q.lower()
        contacts = [c for c in contacts if needle in f"{c.name} {c.company} {c.email}".lower()]
    return [{
        "id": c.id, "name": c.name, "company": c.company, "email": c.email,
        "phone": c.phone, "whatsapp": c.whatsapp, "channels": c.channels,
        "tags": c.tags, "notes": c.notes,
        "conversations": db.query(Conversation).filter(Conversation.contact_id == c.id).count(),
    } for c in contacts]


@app.post("/api/contacts", status_code=201)
def create_contact(payload: ContactIn, db: Session = Depends(get_db),
                   _: User = Depends(current_user)) -> dict:
    contact = Contact(**payload.model_dump())
    db.add(contact)
    db.commit()
    return {"id": contact.id, **payload.model_dump()}


@app.get("/api/contacts/{contact_id}")
def get_contact(contact_id: int, db: Session = Depends(get_db),
                _: User = Depends(current_user)) -> dict:
    contact = db.get(Contact, contact_id)
    if contact is None:
        raise HTTPException(status_code=404, detail="Contacto no encontrado")
    conversations = (
        db.query(Conversation).filter(Conversation.contact_id == contact_id)
        .order_by(Conversation.id.desc()).all()
    )
    return {
        "id": contact.id, "name": contact.name, "company": contact.company,
        "email": contact.email, "phone": contact.phone, "whatsapp": contact.whatsapp,
        "channels": contact.channels, "tags": contact.tags, "notes": contact.notes,
        "conversations": [{
            **conversation_public(c),
            "messages": [message_public(m) for m in db.query(Message)
                         .filter(Message.conversation_id == c.id)
                         .order_by(Message.created_at).all()],
        } for c in conversations],
        "orders": [{
            "code": o.code, "product": o.product, "status": o.status, "total": o.total
        } for o in db.query(Order).filter_by(contact_id=contact_id).all()],
        "solicitudes": [{
            "id": s.id, "tipo": s.tipo, "descripcion": s.descripcion, "estado": s.estado,
            "created_at": s.created_at.isoformat(),
        } for s in db.query(Solicitud).filter_by(contact_id=contact_id)
            .order_by(Solicitud.id.desc()).all()],
    }


@app.get("/api/conversations")
def list_conversations(db: Session = Depends(get_db),
                       _: User = Depends(current_user)) -> list[dict]:
    return [conversation_public(c) for c in
            db.query(Conversation).order_by(Conversation.updated_at.desc()).all()]


@app.get("/api/conversations/{conversation_id}")
def get_conversation(conversation_id: int, db: Session = Depends(get_db),
                     _: None = Depends(conversation_access)) -> dict:
    conversation = db.get(Conversation, conversation_id)
    if conversation is None:
        raise HTTPException(status_code=404, detail="Conversación no encontrada")
    return {
        **conversation_public(conversation),
        "messages": [message_public(m) for m in db.query(Message)
                     .filter(Message.conversation_id == conversation_id)
                     .order_by(Message.created_at).all()],
    }


# ---------- Intervención humana ----------
@app.get("/api/tickets")
def list_tickets(status: str | None = None, db: Session = Depends(get_db),
                 _: User = Depends(require_roles("agente", "supervisor"))) -> list[dict]:
    query = db.query(Ticket)
    if status:
        query = query.filter(Ticket.status == status)
    return [{
        "id": t.id, "conversation_id": t.conversation_id,
        "contact_name": t.conversation.contact.name,
        "channel": t.conversation.channel, "reason": t.reason,
        "status": t.status, "assignee_id": t.assignee_id,
        "created_at": t.created_at.isoformat(),
        "priority": t.priority,
        "sla": tickets.sla_state(t),
        "messages": [message_public(m) for m in db.query(Message)
                     .filter(Message.conversation_id == t.conversation_id)
                     .order_by(Message.id).all()],
    } for t in query.order_by(Ticket.id.desc()).all()]


@app.get("/api/tickets/queue")
def ticket_queue(db: Session = Depends(get_db),
                  _: User = Depends(require_roles("agente", "supervisor"))) -> list[dict]:
    """Cola priorizada del equipo humano: primero lo que incumple el SLA."""
    return [{
        "id": t.id, "conversation_id": t.conversation_id,
        "contact_name": t.conversation.contact.name,
        "channel": t.conversation.channel, "reason": t.reason,
        "status": t.status, "assignee_id": t.assignee_id,
        "created_at": t.created_at.isoformat(),
        "sla": tickets.sla_state(t),
    } for t in tickets.queue(db)]


@app.get("/api/notifications")
def list_notifications(unread: bool = False, db: Session = Depends(get_db),
                       user: User = Depends(current_user)) -> list[dict]:
    """Avisos del equipo humano dentro del CRM (escalados, SLA, asignaciones)."""
    query = db.query(Notification).filter(
        (Notification.target_role == user.role) | (Notification.user_id == user.id))
    if unread:
        query = query.filter(Notification.read_at.is_(None))
    return [{
        "id": n.id, "kind": n.kind, "title": n.title, "body": n.body,
        "ticket_id": n.ticket_id, "conversation_id": n.conversation_id,
        "leida": n.read_at is not None,
        "created_at": n.created_at.isoformat(),
    } for n in query.order_by(Notification.id.desc()).limit(50).all()]


@app.post("/api/notifications/{notification_id}/read")
def read_notification(notification_id: int, db: Session = Depends(get_db),
                      user: User = Depends(current_user)) -> dict:
    notification = db.get(Notification, notification_id)
    if notification is None:
        raise HTTPException(status_code=404, detail="Aviso no encontrado")
    if notification.target_role != user.role and notification.user_id not in (None, user.id):
        raise HTTPException(status_code=403, detail="El aviso no es tuyo")
    if notification.read_at is None:
        notification.read_at = now()
        db.commit()
    return {"ok": True, "id": notification.id}


@app.post("/api/notifications/read-all")
def read_all_notifications(db: Session = Depends(get_db),
                           user: User = Depends(current_user)) -> dict:
    updated = (db.query(Notification)
               .filter((Notification.target_role == user.role) | (Notification.user_id == user.id))
               .filter(Notification.read_at.is_(None)).update({Notification.read_at: now()},
                                                             synchronize_session=False))
    db.commit()
    return {"ok": True, "actualizadas": updated}


@app.post("/api/tickets/{ticket_id}/assign")
def assign_ticket(ticket_id: int, db: Session = Depends(get_db),
                  user: User = Depends(require_roles("agente", "supervisor"))) -> dict:
    ticket = db.get(Ticket, ticket_id)
    if ticket is None:
        raise HTTPException(status_code=404, detail="Ticket no encontrado")
    ticket.assignee_id = user.id
    ticket.status = "en_atencion"
    ticket.conversation.assigned_to = user.id
    tickets.mark_first_response(ticket)
    db.commit()
    return {"ok": True, "assignee": user_public(user)}


@app.post("/api/tickets/{ticket_id}/reply")
async def reply_ticket(ticket_id: int, payload: ReplyIn, db: Session = Depends(get_db),
                       user: User = Depends(require_roles("agente", "supervisor"))) -> dict:
    ticket = db.get(Ticket, ticket_id)
    if ticket is None:
        raise HTTPException(status_code=404, detail="Ticket no encontrado")
    if ticket.status == "resuelto":
        raise HTTPException(status_code=409, detail="El ticket ya está resuelto")
    conversation = ticket.conversation
    ticket.status = "en_atencion"
    ticket.assignee_id = user.id
    conversation.assigned_to = user.id
    conversation.status = "abierta"
    tickets.mark_first_response(ticket)
    message = Message(
        conversation_id=conversation.id, direction="saliente", sender="humano",
        channel=conversation.channel, text=payload.text,
    )
    db.add(message)
    db.add(ActionLog(conversation_id=conversation.id, message_id=message.id,
                     agent="humano", action="responder_ticket",
                     payload={"texto": payload.text}, result={"ticket_id": ticket.id, "usuario": user.email}))
    db.commit()
    delivery = _deliver_human(db, conversation, message)
    db.commit()
    await bus.publish(conversation.id, {
        "type": "mensaje", "conversation_id": conversation.id,
        "reply": {"id": message.id, "text": message.text, "sender": "humano"},
    })
    return {"ok": True, "message_id": message.id, "delivery": delivery}


@app.post("/api/tickets/{ticket_id}/resolve")
async def resolve_ticket(ticket_id: int, payload: ResolveIn, db: Session = Depends(get_db),
                   user: User = Depends(require_roles("agente", "supervisor"))) -> dict:
    ticket = db.get(Ticket, ticket_id)
    if ticket is None:
        raise HTTPException(status_code=404, detail="Ticket no encontrado")
    ticket.status = "resuelto"
    ticket.resolved_at = now()
    ticket.conversation.status = "cerrada"
    ticket.conversation.updated_at = now()
    if payload.satisfaction is not None:
        ticket.conversation.satisfaction = payload.satisfaction
    db.add(ActionLog(conversation_id=ticket.conversation_id, agent="humano",
                     action="resolver_ticket", payload={},
                     result={"ticket_id": ticket.id, "usuario": user.email}))
    closing = Message(
        conversation_id=ticket.conversation_id, direction="saliente", sender="humano",
        channel=ticket.conversation.channel,
        text="Tu caso fue marcado como resuelto. ¡Gracias por contactarnos!",
    )
    db.add(closing)
    db.flush()
    db.commit()
    delivery = _deliver_human(db, ticket.conversation, closing)
    db.commit()
    await bus.publish(ticket.conversation_id, {
        "type": "resuelto", "conversation_id": ticket.conversation_id,
        "reply": {"id": closing.id, "text": closing.text, "sender": "humano"},
    })
    return {"ok": True, "status": "resuelto", "delivery": delivery}


# ---------- Analítica, conocimiento y auditoría ----------
@app.get("/api/analytics/summary")
def analytics_summary(db: Session = Depends(get_db),
                      _: User = Depends(current_user)) -> dict:
    return analytics.summary(db)


@app.get("/api/knowledge")
def list_knowledge(db: Session = Depends(get_db),
                   _: User = Depends(current_user)) -> list[dict]:
    return [{"id": d.id, "title": d.title, "category": d.category, "source": d.source,
             "content": d.content[:160]} for d in db.query(KnowledgeDoc).order_by(KnowledgeDoc.id).all()]


@app.post("/api/knowledge", status_code=201)
def add_knowledge(payload: KnowledgeIn, db: Session = Depends(get_db),
                  _: User = Depends(require_roles("admin"))) -> dict:
    document = rag.add_document(db, payload.title, payload.content, payload.category, payload.source)
    return {"id": document.id, "title": document.title, "category": document.category}


@app.post("/api/knowledge/reindex")
def reindex_knowledge(db: Session = Depends(get_db),
                      _: User = Depends(require_roles("admin"))) -> dict:
    """Recalcula los embeddings de la base de conocimiento con el motor configurado."""
    rag.rebuild_index(db)
    return {"ok": True, "embeddings": embeddings.backend_name(), "dimension": embeddings.dimension}


@app.get("/api/admin/jev-prompt")
def admin_jev_prompt(_: User = Depends(require_roles("admin"))) -> dict:
    """Prompt completo del clasificador JEV (solo administradores)."""
    return jev.prompt_payload()


@app.get("/api/audit")
def audit(limit: int = Query(default=50, le=300), db: Session = Depends(get_db),
          _: User = Depends(current_user)) -> list[dict]:
    return [{
        "id": a.id, "conversation_id": a.conversation_id, "agent": a.agent,
        "action": a.action, "payload": a.payload, "result": a.result,
        "created_at": a.created_at.isoformat(),
    } for a in db.query(ActionLog).order_by(ActionLog.id.desc()).limit(limit).all()]


# ---------- Tiempo real ----------
@app.websocket("/ws/staff")
async def websocket_staff(websocket: WebSocket, token: str) -> None:
    """Canal del equipo humano: avisos de escalado en tiempo real."""
    try:
        payload = decode_token(token)
        if payload.get("kind") != "user":
            raise ValueError("token incorrecto")
    except (KeyError, ValueError, TypeError):
        await websocket.close(code=4401)
        return
    await manager.connect(tickets.STAFF_CHANNEL, websocket)
    try:
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        manager.disconnect(tickets.STAFF_CHANNEL, websocket)


@app.websocket("/ws")
async def websocket_chat(websocket: WebSocket, ticket: str, db: Session = Depends(get_db)) -> None:
    try:
        payload = decode_token(ticket)
        conversation_id = int(payload["conversation_id"])
        if payload.get("kind") != "guest":
            raise ValueError("token incorrecto")
    except (KeyError, ValueError, TypeError):
        await websocket.close(code=4401)
        return
    if db.get(Conversation, conversation_id) is None:
        await websocket.close(code=4404)
        return

    await manager.connect(conversation_id, websocket)
    try:
        while True:
            raw = await websocket.receive_text()
            try:
                data = json.loads(raw)
                text = str(data.get("text", "")).strip()
            except (ValueError, AttributeError):
                text = raw.strip()
            if not text:
                continue
            conversation = db.get(Conversation, conversation_id)
            await process_inbound(db, conversation.contact, text, conversation.channel)
    except WebSocketDisconnect:
        manager.disconnect(conversation_id, websocket)
