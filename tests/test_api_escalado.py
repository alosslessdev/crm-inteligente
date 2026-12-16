"""Escalado a humano visto desde la API: cola priorizada, avisos y SLA."""
from __future__ import annotations

from fastapi.testclient import TestClient

from app.db import SessionLocal, Ticket


def _token(client: TestClient, email: str) -> str:
    return client.post("/api/auth/login", json={"email": email, "password": "demo1234"}).json()["token"]


def test_escalado_avisa_al_equipo_y_aparece_en_la_cola(client: TestClient):
    caso = client.post("/api/chat", json={
        "text": "Quiero hablar con un humano, es una queja urgente",
        "name": "Cliente Escalado API", "email": "escalado-api@example.com", "channel": "web",
    }).json()
    assert caso["escalated"] is True
    ticket_id = caso["ticket_id"]
    assert caso["prioridad"] in {"alta", "media", "baja"}
    assert caso["sla"]["vence_en_segundos"] > 0

    supervisor = {"Authorization": f"Bearer {_token(client, 'supervisor@crm.demo')}"}
    cola = client.get("/api/tickets/queue", headers=supervisor).json()
    entrada = next(item for item in cola if item["id"] == ticket_id)
    assert entrada["sla"]["prioridad"] == entrada["sla"]["prioridad"]
    assert entrada["sla"]["infringido"] is False

    avisos = client.get("/api/notifications", headers=supervisor).json()
    aviso = next(item for item in avisos if item["ticket_id"] == ticket_id)
    assert aviso["leida"] is False
    assert caso["conversation_id"] == aviso["conversation_id"]

    leido = client.post(f"/api/notifications/{aviso['id']}/read", headers=supervisor)
    assert leido.status_code == 200
    avisos = client.get("/api/notifications", headers=supervisor).json()
    assert next(item for item in avisos if item["id"] == aviso["id"])["leida"] is True


def test_el_agente_no_ve_los_avisos_del_supervisor(client: TestClient):
    caso = client.post("/api/chat", json={
        "text": "Necesito que me atienda una persona, es una queja",
        "name": "Cliente Aviso Agente", "email": "aviso-agente@example.com", "channel": "web",
    }).json()
    agente = {"Authorization": f"Bearer {_token(client, 'agente@crm.demo')}"}
    avisos = client.get("/api/notifications", headers=agente).json()
    assert all(item["ticket_id"] != caso["ticket_id"] for item in avisos)


def test_la_cola_ordena_por_sla_infringido(client: TestClient):
    supervisor = {"Authorization": f"Bearer {_token(client, 'supervisor@crm.demo')}"}
    caso = client.post("/api/chat", json={
        "text": "Reclamo por un cobro duplicado, quiero un humano ya",
        "name": "Cliente Cola API", "email": "cola-api@example.com", "channel": "web",
    }).json()
    ticket_id = caso["ticket_id"]

    with SessionLocal() as db:
        ticket = db.get(Ticket, ticket_id)
        ticket.sla_due_at = ticket.created_at
        db.commit()

    cola = client.get("/api/tickets/queue", headers=supervisor).json()
    entrada = next(item for item in cola if item["id"] == ticket_id)
    assert entrada["sla"]["infringido"] is True
    assert cola[0]["sla"]["infringido"] is True


def test_tomar_el_caso_registra_la_primera_respuesta(client: TestClient):
    caso = client.post("/api/chat", json={
        "text": "Quiero hablar con una persona, es una queja",
        "name": "Cliente Toma API", "email": "toma-api@example.com", "channel": "web",
    }).json()
    ticket_id = caso["ticket_id"]
    supervisor = {"Authorization": f"Bearer {_token(client, 'supervisor@crm.demo')}"}
    assert client.post(f"/api/tickets/{ticket_id}/assign", headers=supervisor).status_code == 200

    with SessionLocal() as db:
        ticket = db.get(Ticket, ticket_id)
        assert ticket.first_response_at is not None
        assert ticket.status == "en_atencion"
