#!/usr/bin/env python3
"""Comprobación en vivo de los adaptadores de canal (WhatsApp Cloud API y Gmail).

Uso:

    python3 scripts/check_channels.py --dry-run   # simulación: imprime la petición, sin red
    python3 scripts/check_channels.py             # envío real a los destinatarios de prueba

Variables de entorno por canal:

    WhatsApp: WHATSAPP_TOKEN, WHATSAPP_PHONE_ID, WHATSAPP_TEST_TO
    Gmail:    GMAIL_TOKEN, GMAIL_TEST_TO

Sin credenciales el script no envía nada: indica qué variables faltan y termina con 1.
Los tokens nunca se imprimen: la cabecera `Authorization` se muestra redactada.
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import httpx  # noqa: E402

from app import channels  # noqa: E402
from app.config import settings  # noqa: E402

PLACEHOLDER_TOKEN = "«TOKEN»"
PLACEHOLDER_PHONE_ID = "«WHATSAPP_PHONE_ID»"
PLACEHOLDER_TO = "«WHATSAPP_TEST_TO»"
PLACEHOLDER_EMAIL = "«GMAIL_TEST_TO»"

TEST_TEXT = "Prueba de verificación del CRM inteligente (scripts/check_channels.py)."


def _b64url_decode(data: str) -> str:
    return base64.urlsafe_b64decode(data + "=" * (-len(data) % 4)).decode("utf-8", errors="replace")


def _redact(headers: dict) -> dict:
    """Sustituye el valor de las cabeceras de autorización por un marcador."""
    redacted: dict = {}
    for name, value in headers.items():
        if name.lower() == "authorization":
            scheme = str(value).split(" ", 1)[0] if " " in str(value) else "Bearer"
            redacted[name] = f"{scheme} ***redactado***"
        else:
            redacted[name] = value
    return redacted


def _print_request(title: str, request: dict) -> None:
    print(f"--- {title} ---")
    print(f"{request['method']} {request['url']}")
    print("cabeceras:")
    for name, value in _redact(request.get("headers") or {}).items():
        print(f"  {name}: {value}")
    print("cuerpo:")
    body = request.get("json")
    if body is None:
        print("  (sin cuerpo)")
    elif "raw" in body:
        print(f"  raw (base64url): {body['raw']}")
        print("  raw (MIME decodificado):")
        for line in _b64url_decode(body["raw"]).splitlines():
            print(f"    {line}")
        for key, value in body.items():
            if key != "raw":
                print(f"  {key}: {value}")
    else:
        print(json.dumps(body, indent=2, ensure_ascii=False))
    print()


def _missing(variables: dict) -> list[str]:
    return [name for name, value in variables.items() if not value]


def _whatsapp_request():
    """Devuelve (petición, variables que faltan, destinatario)."""
    provider = os.getenv("WHATSAPP_PROVIDER", settings.whatsapp_provider or "meta").lower()
    settings.whatsapp_provider = provider
    to = os.getenv("WHATSAPP_TEST_TO", "")
    if provider == "baileys":
        missing = _missing({"WHATSAPP_TEST_TO": to})
        recipient = to or PLACEHOLDER_TO
        request = channels.get_adapter("whatsapp").build_request({"whatsapp": recipient}, TEST_TEXT)
        return request, missing, recipient

    token = os.getenv("WHATSAPP_TOKEN", "")
    phone_id = os.getenv("WHATSAPP_PHONE_ID", "")
    missing = _missing({"WHATSAPP_TOKEN": token, "WHATSAPP_PHONE_ID": phone_id, "WHATSAPP_TEST_TO": to})

    settings.whatsapp_token = token or PLACEHOLDER_TOKEN
    settings.whatsapp_phone_id = phone_id or PLACEHOLDER_PHONE_ID
    recipient = to or PLACEHOLDER_TO
    request = channels.get_adapter("whatsapp").build_request({"whatsapp": recipient}, TEST_TEXT)
    return request, missing, recipient


def _gmail_request():
    """Devuelve (petición, variables que faltan, destinatario)."""
    token = os.getenv("GMAIL_TOKEN", "")
    to = os.getenv("GMAIL_TEST_TO", "")
    missing = _missing({"GMAIL_TOKEN": token, "GMAIL_TEST_TO": to})

    settings.gmail_token = token or PLACEHOLDER_TOKEN
    recipient = to or PLACEHOLDER_EMAIL
    request = channels.get_adapter("email").build_request({"email": recipient}, TEST_TEXT)
    return request, missing, recipient


def _provider_message_id(payload: dict) -> str:
    """Extrae el identificador de mensaje de la respuesta de Meta o de Gmail."""
    if not isinstance(payload, dict):
        return ""
    if payload.get("id"):
        return str(payload["id"])
    messages = payload.get("messages") or []
    if messages and isinstance(messages[0], dict):
        return str(messages[0].get("id", ""))
    return ""


def _send_live(title: str, request: dict) -> bool:
    """Ejecuta la petición y muestra el identificador real o el error textual."""
    print(f"--- {title} ---")
    try:
        response = httpx.request(
            request["method"], request["url"],
            headers=request.get("headers") or {}, json=request.get("json"), timeout=30,
        )
    except httpx.HTTPError as exc:
        print(f"error de red: {exc}")
        return False
    if response.status_code >= 400:
        print(f"error HTTP {response.status_code}: {response.text}")
        return False
    try:
        payload = response.json()
    except ValueError:
        payload = {}
    message_id = _provider_message_id(payload)
    if message_id:
        print(f"enviado: id de mensaje {message_id}")
    else:
        print(f"enviado: HTTP {response.status_code} (el proveedor no devolvió id de mensaje)")
    return True


def _dry_run() -> int:
    """Imprime la petición prevista de cada canal sin hacer ninguna llamada de red."""
    print("Simulación: no se envía nada.\n")
    whatsapp_request, whatsapp_missing, _ = _whatsapp_request()
    whatsapp_title = channels.get_adapter("whatsapp").provider
    if whatsapp_request is not None:
        _print_request(whatsapp_title, whatsapp_request)
    else:
        print(f"--- {whatsapp_title} ---\n(no se puede construir la petición)\n")
    if whatsapp_missing:
        print("WhatsApp: variables sin definir -> " + ", ".join(whatsapp_missing) + "\n")

    gmail_request, gmail_missing, _ = _gmail_request()
    if gmail_request is not None:
        _print_request("Gmail API", gmail_request)
    else:
        print("--- Gmail API ---\n(no se puede construir la petición)\n")
    if gmail_missing:
        print("Gmail: variables sin definir -> " + ", ".join(gmail_missing) + "\n")
    return 0


def _live() -> int:
    """Envía los mensajes de prueba a los canales con credenciales completas."""
    fallidos = 0

    whatsapp_request, whatsapp_missing, whatsapp_to = _whatsapp_request()
    whatsapp_title = channels.get_adapter("whatsapp").provider
    if whatsapp_missing:
        print(f"WhatsApp: no se envía nada; faltan variables -> {', '.join(whatsapp_missing)}")
        fallidos += 1
    elif whatsapp_request is None:
        print("WhatsApp: no se envía nada; el adaptador no construyó la petición")
        fallidos += 1
    else:
        print(f"WhatsApp: enviando mensaje de prueba a {whatsapp_to}")
        if not _send_live(whatsapp_title, whatsapp_request):
            fallidos += 1

    gmail_request, gmail_missing, gmail_to = _gmail_request()
    if gmail_missing:
        print(f"Gmail: no se envía nada; faltan variables -> {', '.join(gmail_missing)}")
        fallidos += 1
    elif gmail_request is None:
        print("Gmail: no se envía nada; el adaptador no construyó la petición")
        fallidos += 1
    else:
        print(f"Gmail: enviando mensaje de prueba a {gmail_to}")
        if not _send_live("Gmail API", gmail_request):
            fallidos += 1

    if fallidos:
        print(f"\n{fallidos} canal(es) sin comprobación satisfactoria.")
        return 1
    print("\nTodos los canales con credenciales respondieron correctamente.")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Comprobación en vivo de los canales externos.")
    parser.add_argument("--dry-run", action="store_true",
                        help="Imprime la petición prevista sin hacer llamadas de red.")
    args = parser.parse_args()
    return _dry_run() if args.dry_run else _live()


if __name__ == "__main__":
    raise SystemExit(main())
