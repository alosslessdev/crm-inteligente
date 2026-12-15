"""Contratos de los adaptadores de canal contra el formato real de cada proveedor.

Las pruebas usan los fixtures de `tests/fixtures/` (payloads reales de WhatsApp Cloud API,
Gmail Pub/Sub y Gmail `messages.get?format=full`) y no hacen ninguna llamada de red:
`build_request()` construye la petición HTTP y las credenciales se simulan con `monkeypatch`.
"""
from __future__ import annotations

import base64
import json
from pathlib import Path

import pytest
import httpx

from app import channels
from app.config import settings

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture(autouse=True)
def _sin_oauth_gmail_ambiental(monkeypatch):
    """Las pruebas simulan credenciales; ignoran GMAIL_* reales del entorno."""
    monkeypatch.setattr(settings, "gmail_client_id", "")
    monkeypatch.setattr(settings, "gmail_client_secret", "")
    monkeypatch.setattr(settings, "gmail_refresh_token", "")
    channels._gmail_token_cache["token"] = ""
    channels._gmail_token_cache["expires_at"] = 0.0

WHATSAPP_TEXT_PAYLOAD = json.loads((FIXTURES / "whatsapp_cloud_text.json").read_text(encoding="utf-8"))
WHATSAPP_STATUS_PAYLOAD = json.loads((FIXTURES / "whatsapp_cloud_status.json").read_text(encoding="utf-8"))
GMAIL_PUBSUB_PAYLOAD = json.loads((FIXTURES / "gmail_pubsub.json").read_text(encoding="utf-8"))
GMAIL_MESSAGE_FULL = json.loads((FIXTURES / "gmail_message_full.json").read_text(encoding="utf-8"))
GENERIC_PAYLOAD = json.loads((FIXTURES / "generic_webhook.json").read_text(encoding="utf-8"))


def _b64url_decode(data: str) -> bytes:
    """Decodifica base64url tolerando el padding ausente."""
    return base64.urlsafe_b64decode(data + "=" * (-len(data) % 4))


def _response(status_code: int, payload: dict, url: str) -> httpx.Response:
    """Respuesta real de httpx: `raise_for_status()` necesita la petición asociada."""
    return httpx.Response(status_code, json=payload, request=httpx.Request("GET", url))


def _gmail_pubsub_notification(history_id: str) -> dict:
    """Notificación Pub/Sub con el `historyId` indicado."""
    data = base64.urlsafe_b64encode(json.dumps(
        {"emailAddress": "soporte@crm-demo.com", "historyId": history_id}).encode()).decode()
    return {"message": {"data": data}}


# --------------------------------------------------------------------------- WhatsApp

def test_whatsapp_text_payload_yields_one_message():
    adapter = channels.get_adapter("whatsapp")
    messages = adapter.parse(WHATSAPP_TEXT_PAYLOAD)

    assert len(messages) == 1
    message = messages[0]
    raw_message = WHATSAPP_TEXT_PAYLOAD["entry"][0]["changes"][0]["value"]["messages"][0]
    assert message.external_id == raw_message["id"]
    assert message.external_id.startswith("wamid.")
    assert message.text == raw_message["text"]["body"]
    assert message.contact["whatsapp"] == raw_message["from"]
    assert message.contact["name"] == "Sheena Nelson"
    assert message.channel == "whatsapp"


def test_whatsapp_status_payload_yields_no_messages():
    adapter = channels.get_adapter("whatsapp")
    statuses = WHATSAPP_STATUS_PAYLOAD["entry"][0]["changes"][0]["value"]["statuses"]
    assert statuses, "el fixture debe contener estados reales"

    assert adapter.parse(WHATSAPP_STATUS_PAYLOAD) == []


def test_whatsapp_verification_answers_meta_challenge(monkeypatch):
    """Meta verifica el webhook con `hub.mode`, `hub.verify_token` y `hub.challenge`."""
    monkeypatch.setattr(settings, "whatsapp_verify_token", "crm-verify")
    adapter = channels.get_adapter("whatsapp")

    challenge = adapter.verify({
        "hub.mode": "subscribe",
        "hub.verify_token": "crm-verify",
        "hub.challenge": "1158201444",
    })

    assert challenge == "1158201444"
    assert adapter.verify({"hub.mode": "subscribe", "hub.verify_token": "otro",
                           "hub.challenge": "1158201444"}) is None
    assert adapter.verify({"hub.mode": "unsubscribe", "hub.verify_token": "crm-verify",
                           "hub.challenge": "1158201444"}) is None


def test_whatsapp_build_request_matches_meta_contract(monkeypatch):
    monkeypatch.setattr(settings, "whatsapp_token", "token-de-prueba")
    monkeypatch.setattr(settings, "whatsapp_phone_id", "123")

    request = channels.get_adapter("whatsapp").build_request(
        {"whatsapp": "+34600123456"}, "¿Dónde está mi pedido PED-1042?"
    )

    assert request is not None
    assert request["url"] == "https://graph.facebook.com/v20.0/123/messages"
    assert request["method"] == "POST"
    assert request["headers"]["Authorization"] == "Bearer token-de-prueba"
    assert request["json"] == {
        "messaging_product": "whatsapp",
        "to": "34600123456",
        "type": "text",
        "text": {"body": "¿Dónde está mi pedido PED-1042?"},
    }


def test_whatsapp_build_request_without_credentials_returns_none(monkeypatch):
    monkeypatch.setattr(settings, "whatsapp_token", "")
    monkeypatch.setattr(settings, "whatsapp_phone_id", "")
    adapter = channels.get_adapter("whatsapp")

    assert adapter.build_request({"whatsapp": "34600123456"}, "hola") is None

    monkeypatch.setattr(settings, "whatsapp_token", "token-de-prueba")
    assert adapter.build_request({"whatsapp": "34600123456"}, "hola") is None


# ----------------------------------------------------------------------------- Gmail

def test_gmail_pubsub_fixture_decodes_to_notification():
    data = GMAIL_PUBSUB_PAYLOAD["message"]["data"]
    decoded = json.loads(base64.urlsafe_b64decode(data))

    assert decoded["emailAddress"] == "soporte@crm-demo.com"
    assert decoded["historyId"] == "9876543210"
    assert GMAIL_PUBSUB_PAYLOAD["message"]["messageId"]


def test_gmail_message_full_fixture_matches_api_shape():
    payload = GMAIL_MESSAGE_FULL["payload"]
    headers = {header["name"].lower(): header["value"] for header in payload["headers"]}

    assert headers["from"] == "Sheena Nelson <sheena.nelson@example.com>"
    assert headers["subject"] == "Estado de mi pedido PED-1042"
    assert headers["message-id"] == "<CAF+abc123@mail.example.com>"
    assert GMAIL_MESSAGE_FULL["snippet"]
    body = _b64url_decode(payload["body"]["data"]).decode("utf-8")
    assert body == GMAIL_MESSAGE_FULL["snippet"]
    assert channels._gmail_body(payload) == body


def test_gmail_pubsub_payload_without_token_does_not_call_network(monkeypatch):
    monkeypatch.setattr(settings, "gmail_token", "")

    assert channels.get_adapter("email").parse(GMAIL_PUBSUB_PAYLOAD) == []


def test_gmail_parse_reads_real_history_and_message(monkeypatch):
    """El parseo de Pub/Sub debe extraer el mensaje usando la forma real de la API."""
    monkeypatch.setattr(settings, "gmail_token", "token-de-prueba")
    history_response = {
        "history": [{
            "id": "9876543210",
            "messages": [{"id": "18c1f2a3b4d5e6f7", "threadId": "18c1f2a3b4d5e6f7"}],
            "messagesAdded": [{"message": {"id": "18c1f2a3b4d5e6f7",
                                           "threadId": "18c1f2a3b4d5e6f7"}}],
        }],
        "historyId": "9876543211",
    }
    requested: list[str] = []

    def fake_get(url: str, **kwargs):
        requested.append(url)
        if "/history" in url:
            return _response(200, history_response, url)
        if "/messages/" in url:
            return _response(200, GMAIL_MESSAGE_FULL, url)
        return _response(200, {"messages": [{"id": "18c1f2a3b4d5e6f7"}]}, url)

    monkeypatch.setattr(channels.httpx, "get", fake_get)
    monkeypatch.setattr(channels, "state_store", channels.ChannelStateStore(
        reader=lambda channel, key: "9876543210",
        writer=lambda channel, key, value: None,
    ))

    messages = channels.GmailAdapter().parse(GMAIL_PUBSUB_PAYLOAD)

    assert len(messages) == 1
    message = messages[0]
    assert message.external_id == "<CAF+abc123@mail.example.com>"
    assert message.text == GMAIL_MESSAGE_FULL["snippet"]
    assert message.contact["email"] == "sheena.nelson@example.com"
    assert message.contact["name"] == "Sheena Nelson"
    assert message.channel == "email"
    assert any("/users/me/history" in url for url in requested)


def test_gmail_cold_start_syncs_recent_inbox_without_history_call(monkeypatch):
    """Sin `historyId` guardado no se llama a `users.history.list` (la API exige el parámetro).

    `users.history.list` responde 400 ("Missing/invalid parameter: startHistoryId") si falta,
    así que el arranque en frío usa la sincronización de respaldo de la bandeja reciente.
    """
    monkeypatch.setattr(settings, "gmail_token", "token-de-prueba")
    requested: list[tuple[str, dict]] = []

    def fake_get(url: str, **kwargs):
        requested.append((url, dict(kwargs.get("params") or {})))
        if "/messages/" in url:
            return _response(200, GMAIL_MESSAGE_FULL, url)
        return _response(200, {"messages": [{"id": "18c1f2a3b4d5e6f7"}]}, url)

    monkeypatch.setattr(channels.httpx, "get", fake_get)
    monkeypatch.setattr(channels, "state_store", channels.ChannelStateStore())

    adapter = channels.GmailAdapter()
    messages = adapter.parse(_gmail_pubsub_notification("H1"))

    assert len(messages) == 1
    assert messages[0].external_id == "<CAF+abc123@mail.example.com>"
    assert not [url for url, _ in requested if "/users/me/history" in url]
    listing = next((params for url, params in requested if url.endswith("/users/me/messages")), {})
    assert listing["q"] == "in:inbox"
    assert adapter.last_history_id == "H1"


def test_gmail_history_uses_start_history_id_after_first_notification(monkeypatch):
    """Con `historyId` guardado, la consulta usa `startHistoryId` y lo actualiza."""
    monkeypatch.setattr(settings, "gmail_token", "token-de-prueba")
    adapter = channels.GmailAdapter()
    history_params: list[dict] = []

    def fake_get(url: str, **kwargs):
        params = dict(kwargs.get("params") or {})
        if "/history" in url:
            history_params.append(params)
            return _response(200, {"history": [], "historyId": "H2"}, url)
        return _response(200, {"messages": []}, url)

    monkeypatch.setattr(channels.httpx, "get", fake_get)
    monkeypatch.setattr(channels, "state_store", channels.ChannelStateStore(
        reader=lambda channel, key: "H1",
        writer=lambda channel, key, value: None,
    ))

    adapter.parse(_gmail_pubsub_notification("H2"))

    assert history_params[0]["historyTypes"] == "messageAdded"
    assert history_params[0]["startHistoryId"] == "H1"


def test_gmail_expired_history_falls_back_to_recent_sync(monkeypatch):
    """Un 404 en `users.history.list` significa historial caducado: sincronización completa."""
    monkeypatch.setattr(settings, "gmail_token", "token-de-prueba")
    requested: list[str] = []

    def fake_get(url: str, **kwargs):
        requested.append(url)
        if "/history" in url:
            return _response(404, {"error": {"code": 404, "message": "Not Found"}}, url)
        if "/messages/" in url:
            return _response(200, GMAIL_MESSAGE_FULL, url)
        return _response(200, {"messages": [{"id": "18c1f2a3b4d5e6f7"}]}, url)

    monkeypatch.setattr(channels.httpx, "get", fake_get)
    monkeypatch.setattr(channels, "state_store", channels.ChannelStateStore(
        reader=lambda channel, key: "1",
        writer=lambda channel, key, value: None,
    ))

    adapter = channels.GmailAdapter()
    messages = adapter.parse(_gmail_pubsub_notification("H9"))

    assert len(messages) == 1
    assert any(url.endswith("/users/me/messages") for url in requested)


def test_gmail_api_error_returns_no_messages(monkeypatch):
    """Un 401 de Gmail se registra y el parseo devuelve cero mensajes, sin excepción."""
    monkeypatch.setattr(settings, "gmail_token", "token-de-prueba")

    def fake_get(url: str, **kwargs):
        return _response(401, {"error": {"code": 401, "message": "Invalid Credentials"}}, url)

    monkeypatch.setattr(channels.httpx, "get", fake_get)
    monkeypatch.setattr(channels, "state_store", channels.ChannelStateStore(
        reader=lambda channel, key: "H1",
        writer=lambda channel, key, value: None,
    ))

    assert channels.GmailAdapter().parse(_gmail_pubsub_notification("H2")) == []


def test_gmail_build_request_produces_valid_raw_mime(monkeypatch):
    monkeypatch.setattr(settings, "gmail_token", "token-de-prueba")
    adapter = channels.get_adapter("email")

    request = adapter.build_request(
        {"email": "cliente@example.com"}, "Tu pedido PED-1042 está en camino.",
        {"in_reply_to": "<CAF+abc123@mail.example.com>", "thread_id": "18c1f2a3b4d5e6f7"},
    )

    assert request is not None
    assert request["url"] == "https://gmail.googleapis.com/gmail/v1/users/me/messages/send"
    assert request["method"] == "POST"
    assert request["headers"]["Authorization"] == "Bearer token-de-prueba"
    assert "raw" in request["json"]

    raw = _b64url_decode(request["json"]["raw"]).decode("utf-8")
    assert "Tu pedido PED-1042 está en camino." in raw
    assert "In-Reply-To: <CAF+abc123@mail.example.com>" in raw
    assert "References: <CAF+abc123@mail.example.com>" in raw
    assert raw.startswith("To: cliente@example.com")


def test_gmail_build_request_without_credentials_returns_none(monkeypatch):
    monkeypatch.setattr(settings, "gmail_token", "")

    assert channels.get_adapter("email").build_request({"email": "cliente@example.com"}, "hola") is None


# --------------------------------------------------------------------- Webhook genérico

def test_generic_payload_uses_adapter_channel():
    adapter = channels.get_adapter("web")
    messages = adapter.parse(GENERIC_PAYLOAD)

    assert len(messages) == 1
    message = messages[0]
    assert message.external_id == GENERIC_PAYLOAD["external_id"]
    assert message.text == GENERIC_PAYLOAD["text"]
    assert message.contact["email"] == GENERIC_PAYLOAD["contact"]["email"]
    assert message.channel == adapter.name


@pytest.mark.parametrize("channel", ["web", "instagram"])
def test_generic_adapter_has_no_outgoing_request(channel):
    assert channels.get_adapter(channel).build_request({"email": "a@example.com"}, "hola") is None
