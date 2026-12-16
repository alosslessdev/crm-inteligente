"""Adaptadores de canal: normalizan mensajes entrantes y entregan respuestas salientes.

Cada adaptador traduce el payload del proveedor a `InboundMessage` y, si hay credenciales
configuradas, envía la respuesta por la API del proveedor. `build_request()` separa la
construcción de la petición HTTP del envío, para poder verificarla sin red.
"""
from __future__ import annotations

import base64
import json
import logging
import time
from dataclasses import dataclass, field
from email.header import Header, decode_header

import httpx

from .config import settings

logger = logging.getLogger(__name__)

GRAPH_API = "https://graph.facebook.com/v20.0"
GMAIL_API = "https://gmail.googleapis.com/gmail/v1"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"

_gmail_token_cache: dict = {"token": "", "expires_at": 0.0}
_gmail_identity_cache: dict = {"email": ""}
_AUTOMATED_LOCAL_PARTS = {
    "mailer-daemon", "postmaster", "noreply", "no-reply", "do-not-reply",
    "donotreply", "notifications",
}


def gmail_access_token() -> str:
    """Devuelve un access token de Gmail vigente.

    Si hay GMAIL_CLIENT_ID + GMAIL_CLIENT_SECRET + GMAIL_REFRESH_TOKEN renueva el token
    automáticamente (los access tokens de Google caducan en ~1 hora); si no, usa GMAIL_TOKEN.
    """
    if settings.gmail_client_id and settings.gmail_client_secret and settings.gmail_refresh_token:
        if _gmail_token_cache["token"] and _gmail_token_cache["expires_at"] > time.time() + 60:
            return _gmail_token_cache["token"]
        try:
            response = httpx.post(
                GOOGLE_TOKEN_URL,
                data={
                    "client_id": settings.gmail_client_id,
                    "client_secret": settings.gmail_client_secret,
                    "refresh_token": settings.gmail_refresh_token,
                    "grant_type": "refresh_token",
                },
                timeout=10,
            )
            response.raise_for_status()
            payload = response.json()
            token = str(payload.get("access_token", ""))
            if token:
                _gmail_token_cache["token"] = token
                _gmail_token_cache["expires_at"] = time.time() + int(payload.get("expires_in", 3500))
                return token
        except (httpx.HTTPError, ValueError) as exc:
            logger.error("no se pudo renovar el token de Gmail: %s", exc)
    return settings.gmail_token


def gmail_own_address() -> str:
    """Dirección del buzón autenticado (cacheada) para no responder a mensajes propios."""
    cached = _gmail_identity_cache["email"]
    if cached:
        return cached
    token = gmail_access_token()
    if not token:
        return ""
    try:
        response = httpx.get(f"{GMAIL_API}/users/me/profile",
                             headers={"Authorization": f"Bearer {token}"}, timeout=10)
        response.raise_for_status()
        email = str(response.json().get("emailAddress", "")).strip().lower()
    except (httpx.HTTPError, ValueError):
        return ""
    if email:
        _gmail_identity_cache["email"] = email
    return email


def _normalize_email(email: str) -> str:
    """Normaliza correo para comparar identidades (sin +alias y sin puntos en Gmail)."""
    email = (email or "").strip().lower()
    if "@" not in email:
        return email
    local, domain = email.split("@", 1)
    local = local.split("+", 1)[0]
    if domain in {"gmail.com", "googlemail.com"}:
        local = local.replace(".", "")
        domain = "gmail.com"
    return f"{local}@{domain}"


def _is_automated_email(headers_map: dict[str, str], sender_email: str) -> bool:
    """Detecta correos automáticos, listas, newsletters y rebotes que no requieren respuesta."""
    auto_submitted = headers_map.get("auto-submitted", "").strip().lower()
    if auto_submitted and auto_submitted != "no":
        return True
    if headers_map.get("x-autoreply") or headers_map.get("x-autorespond"):
        return True
    if headers_map.get("precedence", "").strip().lower() in {"bulk", "list", "junk", "auto_reply"}:
        return True
    if headers_map.get("list-id") or headers_map.get("list-unsubscribe"):
        return True
    if "multipart/report" in headers_map.get("content-type", "").lower():
        return True
    subject = headers_map.get("subject", "").strip().lower()
    if subject.startswith(("delivery status notification", "undeliverable",
                           "mail delivery failed", "delivery failure")):
        return True
    local = sender_email.split("@", 1)[0].lower().split("+", 1)[0]
    return local in _AUTOMATED_LOCAL_PARTS


class ChannelStateStore:
    """Estado persistente por canal (por ejemplo el último `historyId` de Gmail)."""

    def __init__(self, reader=None, writer=None) -> None:
        self.reader = reader or (lambda channel, key: "")
        self.writer = writer or (lambda channel, key, value: None)

    def read(self, channel: str, key: str) -> str:
        return self.reader(channel, key) or ""

    def write(self, channel: str, key: str, value: str) -> None:
        self.writer(channel, key, value)


state_store = ChannelStateStore()


def bind_state_store(reader, writer) -> None:
    """Conecta el almacén de estado con la base de datos (lo llama el arranque de la API)."""
    state_store.reader = reader
    state_store.writer = writer


@dataclass
class InboundMessage:
    external_id: str
    text: str
    contact: dict = field(default_factory=dict)
    channel: str = "web"
    provider_message_id: str = ""
    thread_id: str = ""
    subject: str = ""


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
                provider_message_id=str(item.get("provider_message_id") or external_id),
                thread_id=str(item.get("thread_id") or ""),
                subject=str(item.get("subject") or ""),
            ))
        return messages

    def build_request(self, contact: dict, text: str, context: dict | None = None) -> dict | None:
        """Petición HTTP de salida; None si el canal no tiene API configurada."""
        return None

    def send(self, contact: dict, text: str, context: dict | None = None) -> Delivery:
        request = self.build_request(contact, text, context)
        if request is None:
            return Delivery(False, "envío no configurado para este canal")
        try:
            response = httpx.request(
                request["method"], request["url"], headers=request.get("headers") or {},
                json=request.get("json"), timeout=15,
            )
            response.raise_for_status()
            return Delivery(True, f"enviado ({response.status_code}): {_message_id(response.json())}")
        except httpx.HTTPError as exc:
            return Delivery(False, f"error de {self.provider}: {exc}")


def _message_id(payload: dict) -> str:
    if not isinstance(payload, dict):
        return ""
    if payload.get("id"):
        return str(payload["id"])
    messages = payload.get("messages") or []
    if messages and isinstance(messages[0], dict):
        return str(messages[0].get("id", ""))
    return ""


class GenericAdapter(ChannelAdapter):
    def parse(self, payload: dict) -> list[InboundMessage]:
        return self.parse_generic(payload)


class WhatsAppAdapter(ChannelAdapter):
    name = "whatsapp"

    @property
    def provider(self) -> str:
        if settings.whatsapp_provider == "baileys":
            return "WhatsApp Web (Baileys)"
        return "WhatsApp Business Cloud API"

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
                    identifier = str(item.get("id") or "")
                    messages.append(InboundMessage(
                        external_id=identifier, text=text,
                        contact={"name": profiles.get(wa_id, ""), "whatsapp": wa_id, "channel": "whatsapp"},
                        channel="whatsapp", provider_message_id=identifier,
                    ))
        return messages

    def build_request(self, contact: dict, text: str, context: dict | None = None) -> dict | None:
        recipient = str(contact.get("whatsapp") or contact.get("phone") or "")
        if not recipient:
            return None
        if settings.whatsapp_provider == "baileys":
            digits = "".join(character for character in recipient if character.isdigit())
            if not digits:
                return None
            headers = {"Content-Type": "application/json"}
            if settings.whatsapp_bridge_token:
                headers["Authorization"] = f"Bearer {settings.whatsapp_bridge_token}"
            return {
                "url": f"{settings.whatsapp_bridge_url}/send",
                "method": "POST",
                "headers": headers,
                "json": {"to": digits, "text": text},
            }
        if not (settings.whatsapp_token and settings.whatsapp_phone_id):
            return None
        return {
            "url": f"{GRAPH_API}/{settings.whatsapp_phone_id}/messages",
            "method": "POST",
            "headers": {"Authorization": f"Bearer {settings.whatsapp_token}"},
            "json": {
                "messaging_product": "whatsapp",
                "to": recipient.lstrip("+"),
                "type": "text",
                "text": {"body": text},
            },
        }


class GmailAdapter(ChannelAdapter):
    name = "email"
    provider = "Gmail API (Pub/Sub push)"

    def __init__(self) -> None:
        # Último historyId procesado: `users.history.list` exige `startHistoryId` y devuelve los
        # registros posteriores. Se guarda en memoria y también en el almacén de estado, para que
        # un reinicio no pierda el correo pendiente.
        self.last_history_id: str = ""

    def _start_history_id(self) -> str:
        if self.last_history_id:
            return self.last_history_id
        stored = state_store.read("email", "last_history_id")
        if stored:
            self.last_history_id = stored
        return self.last_history_id

    def _remember_history_id(self, value: str) -> None:
        if not value:
            return
        self.last_history_id = value
        try:
            state_store.write("email", "last_history_id", value)
        except Exception as exc:  # el estado es una ayuda, no debe romper la atención
            logger.warning("no se pudo guardar el historyId de Gmail: %s", exc)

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
        if not gmail_access_token():
            return []
        return self._fetch_messages(str(data.get("historyId", "")))

    def _fetch_messages(self, notification_history_id: str) -> list[InboundMessage]:
        token = gmail_access_token()
        if not token:
            return []
        headers = {"Authorization": f"Bearer {token}"}
        start_history_id = self._start_history_id()
        ids: set[str] = set()
        latest_history_id = notification_history_id
        try:
            if start_history_id:
                response = httpx.get(f"{GMAIL_API}/users/me/history", headers=headers,
                                    params={"historyTypes": "messageAdded",
                                            "startHistoryId": start_history_id}, timeout=10)
                if response.status_code == 404:
                    # El historial expiró: Gmail pide una sincronización completa.
                    logger.warning("historyId %s caducado: sincronización completa", start_history_id)
                    return self._fetch_recent_messages(headers)
                response.raise_for_status()
                history = response.json()
                for item in history.get("history", []) or []:
                    for added in item.get("messagesAdded", []) or []:
                        message_id = (added.get("message") or {}).get("id")
                        if message_id:
                            ids.add(str(message_id))
                    for message in item.get("messages", []) or []:
                        if message.get("id"):
                            ids.add(str(message["id"]))
                latest_history_id = str(history.get("historyId") or notification_history_id or "")
            else:
                # Arranque en frío: sin historyId guardado se sincroniza la bandeja reciente.
                logger.info("sin historyId previo: se sincroniza la bandeja reciente de Gmail")
                return self._fetch_recent_messages(headers, notification_history_id)

            messages = []
            for message_id in list(ids)[:5]:
                raw = self._fetch_message(headers, message_id)
                if raw is None:
                    continue
                inbound = self._to_inbound(raw, message_id)
                if inbound is not None:
                    messages.append(inbound)
            self._remember_history_id(latest_history_id)
            return messages
        except httpx.HTTPError as exc:
            logger.error("error de la API de Gmail: %s", exc)
            return []
        except (KeyError, ValueError, TypeError) as exc:
            logger.error("respuesta inesperada de Gmail: %s", exc)
            return []

    def _fetch_message(self, headers: dict, message_id: str) -> dict | None:
        response = httpx.get(f"{GMAIL_API}/users/me/messages/{message_id}", headers=headers,
                             params={"format": "full"}, timeout=10)
        response.raise_for_status()
        return response.json()

    def _fetch_recent_messages(self, headers: dict, notification_history_id: str = "") -> list[InboundMessage]:
        listing = httpx.get(f"{GMAIL_API}/users/me/messages", headers=headers,
                            params={"q": "in:inbox", "maxResults": 5}, timeout=10)
        listing.raise_for_status()
        ids = [str(item.get("id")) for item in listing.json().get("messages", []) or [] if item.get("id")]
        messages = []
        for message_id in ids:
            raw = self._fetch_message(headers, message_id)
            if raw is None:
                continue
            inbound = self._to_inbound(raw, message_id)
            if inbound is not None:
                messages.append(inbound)
        self._remember_history_id(notification_history_id)
        return messages

    def _to_inbound(self, raw: dict, message_id: str) -> InboundMessage | None:
        # Los mensajes enviados por este buzón (respuestas del CRM o pruebas a sí mismo)
        # llevan la etiqueta SENT; procesarlos como entrantes causaría un bucle de respuestas.
        labels = {str(label).upper() for label in (raw.get("labelIds") or [])}
        if "SENT" in labels:
            return None
        accepted = {str(label).upper() for label in (settings.gmail_watch_labels or ["INBOX"])}
        if accepted and not (labels & accepted):
            return None
        headers_map = {h["name"].lower(): h["value"] for h in raw.get("payload", {}).get("headers", [])}
        sender = _decode_mime_header(headers_map.get("from", ""))
        email = sender.split("<")[-1].rstrip(">").strip() if "<" in sender else sender
        own = gmail_own_address()
        if own and _normalize_email(email) == _normalize_email(own):
            return None
        if _is_automated_email(headers_map, email):
            return None
        body = _gmail_body(raw.get("payload", {})) or raw.get("snippet", "")
        if not body.strip():
            return None
        message_id_header = headers_map.get("message-id", message_id)
        return InboundMessage(
            external_id=message_id_header,
            text=body.strip(),
            contact={"name": sender.split("<")[0].strip().strip('"'), "email": email, "channel": "email"},
            channel="email",
            provider_message_id=message_id_header,
            thread_id=str(raw.get("threadId", "")),
            subject=_decode_mime_header(headers_map.get("subject", "")),
        )

    def build_request(self, contact: dict, text: str, context: dict | None = None) -> dict | None:
        token = gmail_access_token()
        if not token:
            return None
        recipient = str(contact.get("email") or "")
        if not recipient:
            return None
        context = context or {}
        subject = context.get("subject") or "Respuesta de soporte"
        raw = _gmail_mime(
            recipient, subject, text,
            in_reply_to=context.get("in_reply_to"),
            references=context.get("references") or context.get("in_reply_to"),
        )
        body: dict = {"raw": raw}
        if context.get("thread_id"):
            body["threadId"] = context["thread_id"]
        return {
            "url": f"{GMAIL_API}/users/me/messages/send",
            "method": "POST",
            "headers": {"Authorization": f"Bearer {token}"},
            "json": body,
        }


def _decode_mime_header(value: str) -> str:
    """Decodifica encabezados RFC 2047 (`=?utf-8?q?...?=`) que devuelve la API de Gmail."""
    if not value or "=?" not in value:
        return value
    try:
        parts = []
        for chunk, charset in decode_header(value):
            if isinstance(chunk, bytes):
                parts.append(chunk.decode(charset or "utf-8", errors="replace"))
            else:
                parts.append(chunk)
        return "".join(parts)
    except (ValueError, LookupError, UnicodeError):
        return value


def _encode_header_value(value: str) -> str:
    """Codifica un encabezado no ASCII como palabra RFC 2047 (evita mojibake en Gmail)."""
    try:
        value.encode("ascii")
        return value
    except UnicodeEncodeError:
        return Header(value, "utf-8", maxlinelen=1000).encode()


def _gmail_mime(to: str, subject: str, body: str, in_reply_to: str | None = None,
               references: str | None = None) -> str:
    headers = [f"To: {_encode_header_value(to)}", f"Subject: {_encode_header_value(subject)}"]
    if in_reply_to:
        headers.append(f"In-Reply-To: {in_reply_to}")
    if references:
        headers.append(f"References: {references}")
    headers += ["MIME-Version: 1.0", "Content-Type: text/plain; charset=UTF-8"]
    raw = "\r\n".join(headers) + "\r\n\r\n" + body
    return base64.urlsafe_b64encode(raw.encode()).decode()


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


def deliver(channel: str, contact: dict, text: str, context: dict | None = None) -> Delivery:
    return get_adapter(channel).send(contact, text, context)
