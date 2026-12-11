"""Adaptadores de canal: normalizan mensajes entrantes y entregan respuestas salientes.

Cada adaptador traduce el payload del proveedor a `InboundMessage` y, si hay credenciales
configuradas, envía la respuesta por la API del proveedor. Sin credenciales el envío se
reporta como omitido y la conversación queda registrada en el CRM.
"""
from __future__ import annotations

import base64
import json
from dataclasses import dataclass, field

import httpx

from .config import settings

GRAPH_API = "https://graph.facebook.com/v20.0"
GMAIL_API = "https://gmail.googleapis.com/gmail/v1"


@dataclass
class InboundMessage:
    external_id: str
    text: str
    contact: dict = field(default_factory=dict)
    channel: str = "web"


@dataclass
class Delivery:
    sent: bool
    detail: str


class ChannelAdapter:
    name = "generic"
    provider = "webhook genérico"

    def verify(self, params: dict) -> str | None:
        """Devuelve el challenge para la verificación de webhook, o None si no aplica."""
        return None

    def parse(self, payload: dict) -> list[InboundMessage]:
        raise NotImplementedError

    def parse_generic(self, payload: dict) -> list[InboundMessage]:
        """Payload normalizado del CRM: {"external_id", "text", "contact"} o {"mensajes": [...]}."""
        items = payload.get("mensajes") or [payload]
        messages: list[InboundMessage] = []
        for item in items:
            text = str(item.get("text") or "").strip()
            external_id = str(item.get("external_id") or "").strip()
            if not text or not external_id:
                continue
            messages.append(InboundMessage(
                external_id=external_id, text=text,
                contact=dict(item.get("contact") or {}), channel=self.name,
            ))
        return messages

    def send(self, contact: dict, text: str) -> Delivery:
        return Delivery(False, "envío no configurado para este canal")


class GenericAdapter(ChannelAdapter):
    def parse(self, payload: dict) -> list[InboundMessage]:
        return self.parse_generic(payload)


class WhatsAppAdapter(ChannelAdapter):
    name = "whatsapp"
    provider = "WhatsApp Business Cloud API"

    def verify(self, params: dict) -> str | None:
        if params.get("hub.mode") == "subscribe" and params.get("hub.verify_token") == settings.whatsapp_verify_token:
            return str(params.get("hub.challenge", ""))
        return None

    def parse(self, payload: dict) -> list[InboundMessage]:
        if "entry" not in payload:
            return self.parse_generic(payload)
        messages: list[InboundMessage] = []
        for entry in payload.get("entry", []) or []:
            for change in entry.get("changes", []) or []:
                value = change.get("value") or {}
                profiles = {c.get("wa_id"): (c.get("profile") or {}).get("name", "")
                            for c in value.get("contacts", []) or []}
                for item in value.get("messages", []) or []:
                    text = ((item.get("text") or {}).get("body") or "").strip()
                    if not text:
                        continue
                    wa_id = str(item.get("from") or "")
                    messages.append(InboundMessage(
                        external_id=str(item.get("id") or ""),
                        text=text,
                        contact={"name": profiles.get(wa_id, ""), "whatsapp": wa_id, "channel": "whatsapp"},
                        channel="whatsapp",
                    ))
        return messages

    def send(self, contact: dict, text: str) -> Delivery:
        if not (settings.whatsapp_token and settings.whatsapp_phone_id):
            return Delivery(False, "credenciales de WhatsApp no configuradas")
        recipient = contact.get("whatsapp") or contact.get("phone") or ""
        if not recipient:
            return Delivery(False, "el contacto no tiene número de WhatsApp")
        try:
            response = httpx.post(
                f"{GRAPH_API}/{settings.whatsapp_phone_id}/messages",
                headers={"Authorization": f"Bearer {settings.whatsapp_token}"},
                json={"messaging_product": "whatsapp", "to": recipient.lstrip("+"),
                      "type": "text", "text": {"body": text}},
                timeout=10,
            )
            response.raise_for_status()
            return Delivery(True, f"enviado a {recipient}")
        except httpx.HTTPError as exc:
            return Delivery(False, f"error de WhatsApp: {exc}")


class GmailAdapter(ChannelAdapter):
    name = "email"
    provider = "Gmail API (Pub/Sub push)"

    def parse(self, payload: dict) -> list[InboundMessage]:
        if "text" in payload and "external_id" in payload:
            return self.parse_generic(payload)
        notification = (payload.get("message") or {}).get("data")
        if not notification:
            return []
        try:
            data = json.loads(base64.urlsafe_b64decode(notification + "=" * (-len(notification) % 4)))
        except (ValueError, json.JSONDecodeError):
            return []
        if not settings.gmail_token:
            return []
        return self._fetch_messages(str(data.get("historyId", "")))

    def _fetch_messages(self, history_id: str) -> list[InboundMessage]:
        headers = {"Authorization": f"Bearer {settings.gmail_token}"}
        messages: list[InboundMessage] = []
        try:
            history = httpx.get(f"{GMAIL_API}/users/me/history", headers=headers,
                                params={"historyId": history_id, "historyTypes": "messageAdded"},
                                timeout=10).json()
            ids = {item["message"]["id"] for item in history.get("history", []) if item.get("messages")}
            for message_id in list(ids)[:5]:
                raw = httpx.get(f"{GMAIL_API}/users/me/messages/{message_id}", headers=headers,
                                params={"format": "full"}, timeout=10).json()
                headers_map = {h["name"].lower(): h["value"] for h in raw.get("payload", {}).get("headers", [])}
                sender = headers_map.get("from", "")
                email = sender.split("<")[-1].rstrip(">").strip() if "<" in sender else sender
                body = _gmail_body(raw.get("payload", {})) or raw.get("snippet", "")
                if not body.strip():
                    continue
                messages.append(InboundMessage(
                    external_id=headers_map.get("message-id", message_id),
                    text=body.strip(),
                    contact={"name": sender.split("<")[0].strip().strip('"'), "email": email, "channel": "email"},
                    channel="email",
                ))
        except httpx.HTTPError:
            return []
        return messages

    def send(self, contact: dict, text: str) -> Delivery:
        if not settings.gmail_token:
            return Delivery(False, "credenciales de Gmail no configuradas")
        recipient = contact.get("email") or ""
        if not recipient:
            return Delivery(False, "el contacto no tiene correo electrónico")
        raw = f"To: {recipient}\r\nSubject: Respuesta de soporte\r\n\r\n{text}".encode()
        encoded = base64.urlsafe_b64encode(raw).decode()
        try:
            response = httpx.post(f"{GMAIL_API}/users/me/messages/send",
                                  headers={"Authorization": f"Bearer {settings.gmail_token}"},
                                  json={"raw": encoded}, timeout=10)
            response.raise_for_status()
            return Delivery(True, f"enviado a {recipient}")
        except httpx.HTTPError as exc:
            return Delivery(False, f"error de Gmail: {exc}")


def _gmail_body(part: dict) -> str:
    if part.get("mimeType") == "text/plain" and part.get("body", {}).get("data"):
        data = part["body"]["data"]
        return base64.urlsafe_b64decode(data + "=" * (-len(data) % 4)).decode(errors="replace")
    for child in part.get("parts", []) or []:
        body = _gmail_body(child)
        if body:
            return body
    return ""


ADAPTERS: dict[str, ChannelAdapter] = {
    "web": GenericAdapter(),
    "whatsapp": WhatsAppAdapter(),
    "email": GmailAdapter(),
    "gmail": GmailAdapter(),
    "instagram": GenericAdapter(),
}


def get_adapter(channel: str) -> ChannelAdapter:
    adapter = ADAPTERS.get(channel)
    if adapter is None:
        adapter = GenericAdapter()
        adapter.name = channel
        adapter.provider = f"webhook genérico ({channel})"
    return adapter


def deliver(channel: str, contact: dict, text: str) -> Delivery:
    return get_adapter(channel).send(contact, text)
