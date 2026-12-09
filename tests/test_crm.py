"""Pruebas de los flujos visibles para el usuario del CRM."""
from fastapi.testclient import TestClient

from app import rag
from app.db import Message, SessionLocal
from app.llm import heuristic_classify


def test_login_and_health(client: TestClient):
    assert client.get("/api/health").json()["status"] == "ok"
    response = client.post("/api/auth/login", json={"email": "admin@crm.demo", "password": "demo1234"})
    assert response.status_code == 200
    assert response.json()["user"]["role"] == "admin"
    bad = client.post("/api/auth/login", json={"email": "admin@crm.demo", "password": "incorrecta"})
    assert bad.status_code == 401


def test_classifier_rules():
    assert heuristic_classify("¿Dónde está mi pedido PED-1042?")["intent"] == "consulta_pedido"
    queja = heuristic_classify("Estoy muy disgustado, quiero una queja urgente")
    assert queja["escalate"] is True and queja["priority"] == "alta"
    assert heuristic_classify("Compartir mi contraseña es 1234")["intent"] == "dato_sensible"
    assert heuristic_classify("hola")["intent"] == "saludo"
    assert heuristic_classify("hablar con un agente humano")["escalate"] is True


def test_sales_agent_answers_and_logs(client: TestClient):
    response = client.post("/api/chat", json={
        "text": "¿Cuánto cuesta el plan Pro?", "name": "Cliente Nuevo",
        "email": "ventas-nuevo@example.com", "channel": "web",
    })
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["classification"]["intent"] == "cotizacion"
    assert data["route"] == "ventas"
    assert data["escalated"] is False
    assert "plan" in data["reply"].lower()
    assert data["ws_ticket"]


def test_executor_consults_order(client: TestClient):
    response = client.post("/api/chat", json={
        "text": "Mi pedido PED-1042 aún no llega",
        "email": "maria@lunastudio.mx", "channel": "whatsapp",
    })
    data = response.json()
    assert data["route"] == "ejecutor"
    assert "PED-1042" in data["reply"]
    assert "En camino" in data["reply"]
    assert data["escalated"] is False


def test_human_handoff_closes_the_loop(client: TestClient):
    customer = client.post("/api/chat", json={
        "text": "Quiero cancelar mi suscripción", "name": "Cliente Cancelación",
        "email": "cancelacion@example.com", "channel": "web",
    }).json()
    assert customer["escalated"] is True
    ticket_id = customer["ticket_id"]

    token = client.post("/api/auth/login", json={"email": "agente@crm.demo", "password": "demo1234"}).json()["token"]
    headers = {"Authorization": f"Bearer {token}"}
    tickets = client.get("/api/tickets", headers=headers).json()
    assert any(t["id"] == ticket_id for t in tickets)

    assert client.post(f"/api/tickets/{ticket_id}/assign", headers=headers).status_code == 200
    reply = client.post(f"/api/tickets/{ticket_id}/reply", headers=headers, json={"text": "Procesamos tu baja."})
    assert reply.status_code == 200
    resolved = client.post(f"/api/tickets/{ticket_id}/resolve", headers=headers, json={"satisfaction": 5})
    assert resolved.status_code == 200

    history = client.get(f"/api/conversations/{customer['conversation_id']}?ticket={customer['ws_ticket']}").json()
    assert any(m["sender"] == "humano" and m["text"] == "Procesamos tu baja." for m in history["messages"])
    assert history["status"] == "cerrada"


def test_webhook_is_idempotent(client: TestClient):
    payload = {"external_id": "webhook-demo-0001", "text": "Hola, necesito ayuda",
               "contact": {"name": "Canal WhatsApp", "email": "whatsapp-demo@example.com"}}
    first = client.post("/api/channels/whatsapp/webhook", json=payload).json()
    second = client.post("/api/channels/whatsapp/webhook", json=payload).json()
    assert first["duplicate"] is False
    assert second["duplicate"] is True
    with SessionLocal() as db:
        assert db.query(Message).filter(Message.external_id == payload["external_id"]).count() == 1


def test_analytics_and_permissions(client: TestClient):
    token = client.post("/api/auth/login", json={"email": "agente@crm.demo", "password": "demo1234"}).json()["token"]
    headers = {"Authorization": f"Bearer {token}"}
    summary = client.get("/api/analytics/summary", headers=headers).json()
    assert len(summary["kpis"]) >= 6
    assert "mensajes_diarios" in summary["series"]
    assert client.post("/api/knowledge", headers=headers, json={
        "title": "x", "content": "y"}).status_code == 403

    admin = client.post("/api/auth/login", json={"email": "admin@crm.demo", "password": "demo1234"}).json()["token"]
    created = client.post("/api/knowledge", headers={"Authorization": f"Bearer {admin}"}, json={
        "title": "Política de prueba", "content": "La garantía dura dos años y cubre defectos de fabricación.",
        "category": "postventa", "source": "test",
    })
    assert created.status_code == 201, created.text


def test_retrieval_uses_knowledge_base(client: TestClient):
    with SessionLocal() as db:
        results = rag.retrieve(db, "¿cuánto cuesta el plan pro?", k=3)
        assert results
        assert any("precio" in doc.title.lower() or "planes" in doc.content.lower() for doc, _ in results)
