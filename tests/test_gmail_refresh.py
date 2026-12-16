"""Pruebas del refresco automático del token OAuth de Gmail."""
from __future__ import annotations

import base64
from email import message_from_bytes
from email.policy import default as default_policy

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


def _gmail_raw(headers: dict | None = None, sender: str = "Cliente <cliente@example.com>") -> dict:
    all_headers = [
        {"name": "From", "value": sender},
        {"name": "Message-ID", "value": "<m@example.com>"},
    ]
    for key, value in (headers or {}).items():
        all_headers.append({"name": key, "value": value})
    return {
        "id": "m1",
        "threadId": "t1",
        "labelIds": ["INBOX"],
        "snippet": "Hola",
        "payload": {
            "headers": all_headers,
            "mimeType": "text/plain",
            "body": {"data": "aG9sYQ"},
        },
    }


def test_gmail_ignores_messages_sent_by_own_mailbox():
    raw = _gmail_raw()
    raw["labelIds"] = ["SENT", "INBOX"]
    assert channels.GmailAdapter()._to_inbound(raw, "m1") is None


def test_gmail_ignores_messages_from_own_address_and_plus_alias(monkeypatch):
    monkeypatch.setattr(channels, "gmail_own_address", lambda: "soporte@crm.demo")
    adapter = channels.GmailAdapter()
    assert adapter._to_inbound(_gmail_raw(sender="Soporte <soporte@crm.demo>"), "m1") is None
    assert adapter._to_inbound(_gmail_raw(sender="Soporte <soporte+crm@crm.demo>"), "m1") is None


def test_gmail_mime_encodes_non_ascii_subject_and_decodes_it():
    raw = channels._gmail_mime("cliente@example.com", "Consulta de atención", "Hola")
    data = base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4))
    msg = message_from_bytes(data, policy=default_policy)
    assert msg["Subject"] == "Consulta de atención"
    assert msg.get_content().strip() == "Hola"
    assert channels._decode_mime_header("=?utf-8?q?Consulta_de_atenci=C3=B3n?=") == "Consulta de atención"


def test_gmail_accepts_spam_only_when_watch_includes_spam(monkeypatch):
    monkeypatch.setattr(channels, "gmail_own_address", lambda: "")
    raw = _gmail_raw()
    raw["labelIds"] = ["SPAM", "UNREAD"]
    monkeypatch.setattr(settings, "gmail_watch_labels", ["INBOX"])
    assert channels.GmailAdapter()._to_inbound(raw, "m1") is None
    monkeypatch.setattr(settings, "gmail_watch_labels", ["INBOX", "SPAM"])
    assert channels.GmailAdapter()._to_inbound(raw, "m1") is not None


def test_gmail_ignores_automated_and_bounce_messages(monkeypatch):
    monkeypatch.setattr(channels, "gmail_own_address", lambda: "")
    adapter = channels.GmailAdapter()
    assert adapter._to_inbound(_gmail_raw(headers={"Auto-Submitted": "auto-replied"}), "m1") is None
    assert adapter._to_inbound(_gmail_raw(headers={"Precedence": "list", "List-Id": "<x.lists>"}), "m1") is None
    assert adapter._to_inbound(_gmail_raw(sender="MAILER-DAEMON@example.com"), "m1") is None
    assert adapter._to_inbound(
        _gmail_raw(headers={"Subject": "Delivery Status Notification (Failure)"}), "m1") is None
    assert adapter._to_inbound(_gmail_raw(), "m1") is not None
