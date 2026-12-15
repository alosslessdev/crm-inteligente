"""Pruebas del refresco automático del token OAuth de Gmail."""
from __future__ import annotations

import httpx

from app import channels
from app.config import settings


class _Response:
    def __init__(self, payload: dict, status_code: int = 200) -> None:
        self._payload = payload
        self.status_code = status_code

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise httpx.HTTPError(f"HTTP {self.status_code}")

    def json(self) -> dict:
        return self._payload


def _reset_cache() -> None:
    channels._gmail_token_cache["token"] = ""
    channels._gmail_token_cache["expires_at"] = 0.0


def test_gmail_build_request_refreshes_and_caches_token(monkeypatch):
    _reset_cache()
    calls: list[dict] = []

    def fake_post(url: str, **kwargs):
        calls.append({"url": url, "data": kwargs.get("data")})
        return _Response({"access_token": "nuevo-token", "expires_in": 3600})

    monkeypatch.setattr(channels.httpx, "post", fake_post)
    monkeypatch.setattr(settings, "gmail_token", "")
    monkeypatch.setattr(settings, "gmail_client_id", "cid")
    monkeypatch.setattr(settings, "gmail_client_secret", "secret")
    monkeypatch.setattr(settings, "gmail_refresh_token", "refresh-123")

    request = channels.get_adapter("email").build_request({"email": "cliente@example.com"}, "Hola")
    assert request is not None
    assert request["headers"]["Authorization"] == "Bearer nuevo-token"
    assert len(calls) == 1
    assert calls[0]["url"] == channels.GOOGLE_TOKEN_URL
    assert calls[0]["data"]["grant_type"] == "refresh_token"
    assert calls[0]["data"]["refresh_token"] == "refresh-123"

    # El segundo uso reutiliza el token en caché y no vuelve a llamar a Google.
    channels.gmail_access_token()
    assert len(calls) == 1


def test_gmail_refresh_failure_falls_back_to_static_token(monkeypatch):
    _reset_cache()
    monkeypatch.setattr(channels.httpx, "post", lambda url, **kwargs: _Response({}, status_code=400))
    monkeypatch.setattr(settings, "gmail_token", "token-estatico")
    monkeypatch.setattr(settings, "gmail_client_id", "cid")
    monkeypatch.setattr(settings, "gmail_client_secret", "secret")
    monkeypatch.setattr(settings, "gmail_refresh_token", "refresh-malo")

    assert channels.gmail_access_token() == "token-estatico"


def test_gmail_static_token_without_refresh_config(monkeypatch):
    _reset_cache()
    monkeypatch.setattr(settings, "gmail_token", "solo-token")
    monkeypatch.setattr(settings, "gmail_client_id", "")
    monkeypatch.setattr(settings, "gmail_client_secret", "")
    monkeypatch.setattr(settings, "gmail_refresh_token", "")

    request = channels.get_adapter("email").build_request({"email": "cliente@example.com"}, "Hola")
    assert request is not None
    assert request["headers"]["Authorization"] == "Bearer solo-token"


def test_gmail_ignores_messages_sent_by_own_mailbox():
    raw = {
        "id": "m1",
        "threadId": "t1",
        "labelIds": ["SENT", "INBOX"],
        "snippet": "Respuesta del CRM",
        "payload": {
            "headers": [
                {"name": "From", "value": "Soporte <soporte@example.com>"},
                {"name": "Message-ID", "value": "<reply@example.com>"},
            ],
            "mimeType": "text/plain",
            "body": {"data": "aG9sYQ"},
        },
    }
    assert channels.GmailAdapter()._to_inbound(raw, "m1") is None
