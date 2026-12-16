"""Pruebas del transporte WhatsApp Web (Baileys) del adaptador de canal."""
from __future__ import annotations

import httpx

from app import channels
from app.config import settings


def test_baileys_build_request_targets_the_bridge(monkeypatch):
    monkeypatch.setattr(settings, "whatsapp_provider", "baileys")
    monkeypatch.setattr(settings, "whatsapp_bridge_url", "http://127.0.0.1:8091")
    monkeypatch.setattr(settings, "whatsapp_bridge_token", "")
    adapter = channels.get_adapter("whatsapp")
    request = adapter.build_request({"whatsapp": "+52 55 1234 5678"}, "Hola desde el CRM")
    assert adapter.provider == "WhatsApp Web (Baileys)"
    assert request == {
        "url": "http://127.0.0.1:8091/send",
        "method": "POST",
        "headers": {"Content-Type": "application/json"},
        "json": {"to": "525512345678", "text": "Hola desde el CRM"},
    }


def test_baileys_build_request_includes_bridge_token(monkeypatch):
    monkeypatch.setattr(settings, "whatsapp_provider", "baileys")
    monkeypatch.setattr(settings, "whatsapp_bridge_url", "http://127.0.0.1:8091/")
    monkeypatch.setattr(settings, "whatsapp_bridge_token", "secreto")
    request = channels.get_adapter("whatsapp").build_request({"phone": "34600123456"}, "hola")
    assert request is not None
    assert request["headers"]["Authorization"] == "Bearer secreto"
    assert request["json"] == {"to": "34600123456", "text": "hola"}


def test_baileys_without_recipient_returns_none(monkeypatch):
    monkeypatch.setattr(settings, "whatsapp_provider", "baileys")
    assert channels.get_adapter("whatsapp").build_request({}, "hola") is None
    assert channels.get_adapter("whatsapp").build_request({"whatsapp": "sin dígitos"}, "hola") is None


def test_baileys_send_posts_to_bridge(monkeypatch):
    monkeypatch.setattr(settings, "whatsapp_provider", "baileys")
    monkeypatch.setattr(settings, "whatsapp_bridge_url", "http://127.0.0.1:8091")
    captured: dict = {}

    class FakeResponse:
        status_code = 200

        def raise_for_status(self):
            return None

        def json(self):
            return {"ok": True, "id": "BAE123", "to": "525512345678@s.whatsapp.net"}

    def fake_request(method: str, url: str, **kwargs):
        captured.update(method=method, url=url, headers=kwargs.get("headers"), json=kwargs.get("json"))
        return FakeResponse()

    monkeypatch.setattr(httpx, "request", fake_request)
    delivery = channels.deliver("whatsapp", {"whatsapp": "+52 55 1234 5678"}, "Respuesta")
    assert delivery.sent is True
    assert "BAE123" in delivery.detail
    assert captured["method"] == "POST"
    assert captured["url"] == "http://127.0.0.1:8091/send"
    assert captured["json"] == {"to": "525512345678", "text": "Respuesta"}


def test_baileys_inbound_normalized_payload_parses_as_whatsapp(monkeypatch):
    monkeypatch.setattr(settings, "whatsapp_provider", "baileys")
    payload = {
        "external_id": "BAE-ENTRANTE-1",
        "text": "¿Dónde está mi pedido PED-1042?",
        "contact": {"name": "Cliente WhatsApp", "whatsapp": "525512345678", "channel": "whatsapp"},
    }
    messages = channels.get_adapter("whatsapp").parse(payload)
    assert len(messages) == 1
    message = messages[0]
    assert message.channel == "whatsapp"
    assert message.external_id == "BAE-ENTRANTE-1"
    assert message.contact["whatsapp"] == "525512345678"
