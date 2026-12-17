"""Pruebas de los flujos visibles para el usuario del CRM.

Por defecto corren sin modelo (`JEV_ENGINE=heuristico`) para ser deterministas; las rutas de
inferencia se prueban con un modelo simulado y, opcionalmente, con opencode real.
"""
import base64
import json
import os

import pytest
from fastapi.testclient import TestClient

from app import agents, channels, jev, llm_provider
from app.config import settings
from app.db import Contact, Conversation, Message, SessionLocal, Solicitud
from app.jev import escalation_policy, heuristic_classify
from app.llm_provider import InferenceError, extract_json


def _model(monkeypatch, jev_payload: dict, tool_payload: dict | None = None) -> None:
    """Activa el motor opencode con respuestas simuladas."""
    monkeypatch.setattr(settings, "jev_engine", "opencode")
    monkeypatch.setattr(jev, "complete_json", lambda system, user, engine=None: jev_payload)
    if tool_payload is not None:
        monkeypatch.setattr(agents, "complete_json", lambda system, user: tool_payload)


def test_login_and_health(client: TestClient):
    health = client.get("/api/health").json()
    assert health["status"] == "ok"
    assert health["jev"]["motor"] == "heuristico"
    assert "whatsapp" in health["canales"]
    response = client.post("/api/auth/login", json={"email": "admin@crm.demo", "password": "demo1234"})
    assert response.status_code == 200
    assert response.json()["user"]["role"] == "admin"
    bad = client.post("/api/auth/login", json={"email": "admin@crm.demo", "password": "incorrecta"})
    assert bad.status_code == 401


def test_heuristic_fallback_rules():
    assert heuristic_classify("¿Dónde está mi pedido PED-1042?")["intent"] == "consulta_pedido"
    assert heuristic_classify("Compartir mi contraseña es 1234")["intent"] == "dato_sensible"
    assert heuristic_classify("hola")["intent"] == "saludo"
    assert escalation_policy(heuristic_classify("Estoy muy disgustado, quiero una queja urgente")) is True
    assert escalation_policy(heuristic_classify("hablar con un agente humano")) is True


def test_jev_uses_model_output(monkeypatch):
    _model(monkeypatch, {
        "intent": "cotizacion", "category": "ventas", "priority": "media",
        "tipo_solicitud": "venta", "confidence": 0.91, "agente_sugerido": "ventas",
        "requiere_autorizacion": False, "entidades": {"producto": "plan Pro"},
        "razon": "pregunta de precio",
    })
    result = jev.classify("¿Cuánto cuesta el plan Pro?")
    assert result["source"] == "opencode"
    assert result["intent"] == "cotizacion"
    assert result["tipo_solicitud"] == "venta"
    assert result["entidades"] == {"producto": "plan Pro"}
    assert result["escalate"] is False


def test_jev_normalizes_invalid_model_output(monkeypatch):
    _model(monkeypatch, {"intent": "inventado", "category": "x", "priority": "urgentisimo",
                         "confidence": 5, "entidades": {"secreto": "no"}})
    result = jev.classify("texto ambiguo")
    assert result["intent"] == "consulta_general"
    assert result["category"] == "general"
    assert result["priority"] == "media"
    assert result["confidence"] == 1.0
    assert result["entidades"] == {}
    assert result["escalate"] is False


def test_jev_uses_jev_engine_even_if_agents_use_another(monkeypatch):
    monkeypatch.setattr(settings, "jev_engine", "opencode")
    monkeypatch.setattr(settings, "agent_engine_explicit", "openai")
    seen: dict = {}

    def fake_complete(system: str, user: str, engine: str | None = None) -> str:
        seen["engine"] = engine
        return ('{"intent":"saludo","category":"general","priority":"baja",'
                '"tipo_solicitud":"saludo","confidence":0.9,"agente_sugerido":"ninguno",'
                '"requiere_autorizacion":false,"entidades":{},"razon":"saludo"}')

    monkeypatch.setattr(llm_provider, "complete", fake_complete)
    result = jev.classify("hola")
    assert seen["engine"] == "opencode"
    assert result["source"] == "opencode"


def test_jev_falls_back_when_model_fails(monkeypatch):
    monkeypatch.setattr(settings, "jev_engine", "opencode")

    def boom(system: str, user: str, engine: str | None = None) -> dict:
        raise InferenceError("sin modelo")

    monkeypatch.setattr(jev, "complete_json", boom)
    result = jev.classify("Quiero hablar con un agente humano")
    assert result["source"] == "fallback_heuristico"
    assert result["escalate"] is True


def test_extract_json_tolerates_noise():
    assert extract_json('texto previo {"a": 1} texto posterior') == {"a": 1}
    assert extract_json('```json\n{"a": {"b": "c"}}\n```') == {"a": {"b": "c"}}
    with pytest.raises(InferenceError):
        extract_json("sin json aquí")


def test_chat_accepts_selected_contact(client: TestClient):
    token = client.post("/api/auth/login", json={"email": "admin@crm.demo", "password": "demo1234"}).json()["token"]
    headers = {"Authorization": f"Bearer {token}"}
    created = client.post("/api/contacts", headers=headers, json={
        "name": "Cliente Picker", "email": "picker@example.com", "channels": ["email"],
    })
    assert created.status_code == 201, created.text
    contact_id = created.json()["id"]
    data = client.post("/api/chat", json={
        "text": "¿Cuál es el horario de atención?", "contact_id": contact_id, "channel": "web",
    }).json()
    assert data["conversation_id"]
    with SessionLocal() as db:
        conversation = db.get(Conversation, data["conversation_id"])
        assert conversation.contact_id == contact_id
        contact = db.get(Contact, contact_id)
        assert "web" in contact.channels
    missing = client.post("/api/chat", json={
        "text": "Hola", "contact_id": 99999999, "channel": "web",
    })
    assert missing.status_code == 404


def test_chat_conversation_is_separated_by_channel(client: TestClient, monkeypatch):
    monkeypatch.setattr(channels, "deliver",
                        lambda channel, contact, text, context=None: channels.Delivery(True, "ok"))
    token = client.post("/api/auth/login", json={"email": "admin@crm.demo", "password": "demo1234"}).json()["token"]
    headers = {"Authorization": f"Bearer {token}"}
    created = client.post("/api/contacts", headers=headers, json={
        "name": "Cliente Canales", "email": "canales@example.com", "whatsapp": "50763140399",
    }).json()
    wa = client.post("/api/chat", json={
        "text": "¿Cuál es el horario de atención?", "contact_id": created["id"],
        "channel": "whatsapp",
    }).json()
    web = client.post("/api/chat", json={
        "text": "¿Cuál es el horario de atención?", "contact_id": created["id"], "channel": "web",
    }).json()
    assert wa["conversation_id"] != web["conversation_id"]
    with SessionLocal() as db:
        assert db.get(Conversation, wa["conversation_id"]).channel == "whatsapp"
        assert db.get(Conversation, web["conversation_id"]).channel == "web"


def test_sales_agent_registers_opportunity(client: TestClient):
    response = client.post("/api/chat", json={
        "text": "¿Cuánto cuesta el plan Pro?", "name": "Cliente Nuevo",
        "email": "ventas-nuevo@example.com", "channel": "web",
    })
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["classification"]["intent"] == "cotizacion"
    assert data["route"] == "ventas"
    assert data["action"] == "registrar_oportunidad"
    assert data["escalated"] is False
    assert data["ws_ticket"]


def test_executor_consults_order(client: TestClient):
    data = client.post("/api/chat", json={
        "text": "Mi pedido PED-1042 aún no llega",
        "email": "maria@lunastudio.mx", "channel": "whatsapp",
    }).json()
    assert data["route"] == "ejecutor"
    assert data["action"] == "consultar_pedido"
    assert "PED-1042" in data["reply"]
    assert "En camino" in data["reply"]
    assert data["escalated"] is False


def test_agent_selects_tool_with_model(client: TestClient, monkeypatch):
    _model(
        monkeypatch,
        {"intent": "consulta_pedido", "category": "postventa", "priority": "media",
         "tipo_solicitud": "seguimiento", "confidence": 0.9, "agente_sugerido": "ejecutor",
         "entidades": {"codigo_pedido": "PED-1042"}},
        {"herramienta": "consultar_pedido", "argumentos": {"codigo": "PED-1042"},
         "razon": "consulta de estado"},
    )
    data = client.post("/api/chat", json={
        "text": "¿Dónde está mi pedido PED-1042?", "email": "maria@lunastudio.mx", "channel": "web",
    }).json()
    assert data["action"] == "consultar_pedido"
    assert "PED-1042" in data["reply"] and "En camino" in data["reply"]
    assert data["steps"][0]["paso"] == "seleccion"
    assert data["steps"][0]["fuente"] == "opencode"


def test_agent_creates_request(client: TestClient, monkeypatch):
    _model(
        monkeypatch,
        {"intent": "consulta_general", "category": "postventa", "priority": "media",
         "tipo_solicitud": "accion", "confidence": 0.88, "agente_sugerido": "ejecutor"},
        {"herramienta": "crear_solicitud",
         "argumentos": {"tipo": "devolucion", "descripcion": "Producto dañado"},
         "razon": "solicitud concreta"},
    )
    data = client.post("/api/chat", json={
        "text": "Quiero devolver el producto porque llegó dañado",
        "email": "ana@verdecafe.com", "channel": "web",
    }).json()
    assert data["action"] == "crear_solicitud"
    assert "folio" in data["reply"]
    with SessionLocal() as db:
        assert db.query(Solicitud).filter(Solicitud.tipo == "devolucion").count() >= 1


def test_agent_cannot_read_another_contact_order(client: TestClient, monkeypatch):
    _model(
        monkeypatch,
        {"intent": "consulta_pedido", "category": "postventa", "priority": "media",
         "tipo_solicitud": "seguimiento", "confidence": 0.95, "agente_sugerido": "ejecutor"},
        {"herramienta": "consultar_pedido", "argumentos": {"codigo": "PED-1042"}},
    )
    data = client.post("/api/chat", json={
        "text": "Dame el estado del pedido PED-1042", "email": "carlos@ferreterianorte.com",
        "channel": "web",
    }).json()
    assert data["escalated"] is True
    assert "PED-1042" not in data["reply"]
    assert "humano" in data["reply"]


def test_spam_content_is_not_a_query_nor_complaint_and_gets_no_reply(client: TestClient):
    data = client.post("/api/chat", json={
        "text": "¡Ganaste un premio! Haz clic aquí y verifica tu cuenta para reclamar tu bitcoin",
        "name": "Spam Prueba", "email": "spam-prueba@example.com", "channel": "web",
    }).json()
    assert data["classification"]["tipo_solicitud"] == "no_consulta"
    assert data["classification"]["intent"] in jev.INTENTS
    assert data["route"] == "sin_respuesta"
    assert data["reply_id"] is None
    assert data["escalated"] is False
    with SessionLocal() as db:
        conv = db.get(Conversation, data["conversation_id"])
        assert conv.status == "cerrada"
        mensajes = db.query(Message).filter(Message.conversation_id == conv.id).all()
        assert [m.direction for m in mensajes] == ["entrante"]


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
    assert any("resuelto" in m["text"] for m in history["messages"])
    assert history["status"] == "cerrada"


def test_generic_webhook_is_idempotent(client: TestClient):
    payload = {"external_id": "webhook-demo-0001", "text": "Hola, necesito ayuda",
               "contact": {"name": "Canal WhatsApp", "email": "whatsapp-demo@example.com"}}
    first = client.post("/api/channels/whatsapp/webhook", json=payload).json()
    second = client.post("/api/channels/whatsapp/webhook", json=payload).json()
    assert first["total"] == 1 and first["resultados"][0]["duplicate"] is False
    assert second["resultados"][0]["duplicate"] is True
    with SessionLocal() as db:
        assert db.query(Message).filter(Message.external_id == payload["external_id"]).count() == 1


def test_whatsapp_verification_and_payload(client: TestClient):
    challenge = client.get("/api/channels/whatsapp/webhook", params={
        "hub.mode": "subscribe", "hub.verify_token": "crm-verify", "hub.challenge": "12345"})
    assert challenge.status_code == 200 and challenge.text == "12345"
    rejected = client.get("/api/channels/whatsapp/webhook", params={
        "hub.mode": "subscribe", "hub.verify_token": "incorrecto", "hub.challenge": "1"})
    assert rejected.status_code == 403

    payload = {"entry": [{"changes": [{"value": {
        "contacts": [{"wa_id": "5215550001111", "profile": {"name": "Cliente WhatsApp"}}],
        "messages": [{"id": "wamid.TEST1", "from": "5215550001111", "type": "text",
                      "text": {"body": "Hola, necesito ayuda con mi pedido"}}],
    }}]}]}
    data = client.post("/api/channels/whatsapp/webhook", json=payload).json()
    assert data["total"] == 1
    result = data["resultados"][0]
    assert result["duplicate"] is False
    assert result["delivery"]["enviado"] is False
    with SessionLocal() as db:
        contact = db.query(Contact).filter(Contact.whatsapp == "5215550001111").first()
        assert contact is not None
        assert "whatsapp" in contact.channels


def test_gmail_adapter_parses_notifications():
    adapter = channels.GmailAdapter()
    normalized = adapter.parse({"external_id": "msg-1", "text": "Hola",
                                "contact": {"email": "a@b.com"}})
    assert normalized[0].channel == "email" and normalized[0].external_id == "msg-1"
    notification = base64.urlsafe_b64encode(
        json.dumps({"emailAddress": "a@b.com", "historyId": "123"}).encode()).decode()
    assert adapter.parse({"message": {"data": notification}}) == []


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


def test_admin_jev_prompt_endpoint(client: TestClient, monkeypatch):
    monkeypatch.setattr(settings, "jev_engine", "opencode")
    admin = client.post("/api/auth/login", json={"email": "admin@crm.demo", "password": "demo1234"}).json()["token"]
    response = client.get("/api/admin/jev-prompt", headers={"Authorization": f"Bearer {admin}"})
    assert response.status_code == 200
    data = response.json()
    assert data["engine"] == "opencode"
    assert data["model"] == settings.jev_model
    assert data["system_prompt"] == jev.SYSTEM_PROMPT
    assert "Mensaje a clasificar" in data["user_prompt_template"]
    assert "últimos 4 mensajes" in data["user_prompt_template"]
    assert "text[:200]" in data["user_prompt_template"]
    assert "Mensaje a clasificar: ¿Dónde está mi pedido PED-1042?" in data["example_user_prompt"]
    assert data["example_user_prompt"].count("- ") == 4
    assert "Hola, hice un pedido la semana pasada." not in data["example_user_prompt"]
    assert data["notes"]

    monkeypatch.setattr(settings, "jev_engine", "clef")
    clef_data = client.get("/api/admin/jev-prompt", headers={"Authorization": f"Bearer {admin}"}).json()
    assert clef_data["engine"] == "clef"
    assert clef_data["model"] == settings.clef_model

    assert client.get("/api/admin/jev-prompt").status_code == 401
    for email in ("agente@crm.demo", "supervisor@crm.demo"):
        token = client.post("/api/auth/login", json={"email": email, "password": "demo1234"}).json()["token"]
        forbidden = client.get("/api/admin/jev-prompt", headers={"Authorization": f"Bearer {token}"})
        assert forbidden.status_code == 403


def test_retrieval_uses_knowledge_base(client: TestClient):
    from app import rag
    with SessionLocal() as db:
        results = rag.retrieve(db, "¿cuánto cuesta el plan pro?", k=3)
        assert results
        assert any("precio" in doc.title.lower() or "planes" in doc.content.lower() for doc, _ in results)


@pytest.mark.skipif(os.getenv("JEV_INTEGRATION") != "1", reason="requiere opencode disponible")
def test_jev_with_opencode(monkeypatch):
    monkeypatch.setattr(settings, "jev_engine", os.getenv("JEV_INTEGRATION_ENGINE", "opencode"))
    result = jev.classify("¿Cuánto cuesta el plan Pro?", channel="web", contact_name="Prueba")
    assert result["source"] in {"opencode", "openai"}
    assert result["intent"] in jev.INTENTS
    assert result["tipo_solicitud"] in jev.REQUEST_TYPES
