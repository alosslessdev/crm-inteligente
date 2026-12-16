#!/usr/bin/env python3
"""Prueba end-to-end de WhatsApp con dos sesiones Baileys (usuario simulado -> CRM).

Recorre el camino completo: el mensaje sale de la sesión del usuario (número del cliente)
hacia el número del CRM, el CRM lo clasifica con JEV, el agente responde y la respuesta se
entrega por la sesión del CRM. Comprueba el estado en la base de datos del CRM.

Uso:

    python3 scripts/check_whatsapp_e2e.py
    python3 scripts/check_whatsapp_e2e.py --timeout 90

Variables de entorno (con valores por defecto pensados para este equipo):

    CRM_URL              http://127.0.0.1:8000
    WA_BRIDGE_URL        http://127.0.0.1:8091   sesión del CRM (envía las respuestas)
    WA_BRIDGE_USER_URL   http://127.0.0.1:8092   sesión del usuario simulado
    WA_CRM_NUMBER        50763140302             número del CRM
    WA_USER_NUMBER       50763140303             número del usuario
    DATABASE_URL         la misma que usa el CRM
"""
from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import httpx  # noqa: E402

from app.db import ActionLog, Conversation, Message, SessionLocal  # noqa: E402

CRM_URL = os.getenv("CRM_URL", "http://127.0.0.1:8000").rstrip("/")
BRIDGE_URL = os.getenv("WA_BRIDGE_URL", "http://127.0.0.1:8091").rstrip("/")
BRIDGE_USER_URL = os.getenv("WA_BRIDGE_USER_URL", "http://127.0.0.1:8092").rstrip("/")
CRM_NUMBER = os.getenv("WA_CRM_NUMBER", "50763140302")
USER_NUMBER = os.getenv("WA_USER_NUMBER", "50763140303")

OK = "\033[32mOK\033[0m"
FAIL = "\033[31mFALLO\033[0m"


def check(label: str, condition: bool, detail: str = "") -> bool:
    print(f"[{OK if condition else FAIL}] {label}" + (f" — {detail}" if detail else ""))
    return condition


def bridge_health(url: str) -> dict:
    response = httpx.get(f"{url}/health", timeout=10)
    response.raise_for_status()
    return response.json()


def send_via_bridge(url: str, to: str, text: str) -> dict:
    response = httpx.post(f"{url}/send", json={"to": to, "text": text}, timeout=30)
    response.raise_for_status()
    return response.json()


def wait_for_conversation(marker: str, timeout: float) -> tuple[Conversation | None, list[Message]]:
    """Espera a que el CRM registre el mensaje entrante que lleva la marca única."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        with SessionLocal() as db:
            inbound = (
                db.query(Message)
                .filter(Message.direction == "entrante", Message.text.ilike(f"%{marker}%"))
                .order_by(Message.id.desc())
                .first()
            )
            if inbound is not None:
                conversation = db.get(Conversation, inbound.conversation_id)
                messages = (
                    db.query(Message)
                    .filter(Message.conversation_id == conversation.id)
                    .order_by(Message.created_at)
                    .all()
                )
                return conversation, list(messages)
        time.sleep(2)
    return None, []


def main() -> int:
    parser = argparse.ArgumentParser(description="Prueba end-to-end de WhatsApp (usuario -> CRM)")
    parser.add_argument("--timeout", type=float, default=60.0, help="Segundos de espera del CRM")
    parser.add_argument("--text", default="", help="Mensaje de prueba (por defecto, uno con marca)")
    args = parser.parse_args()

    marker = f"[e2e {int(time.time())}]"
    text = args.text or f"Hola, ¿cuál es el horario de atención? {marker}"
    print(f"CRM      : {CRM_URL}")
    print(f"Puente   : {BRIDGE_URL} (CRM) · {BRIDGE_USER_URL} (usuario)")
    print(f"Números  : usuario {USER_NUMBER} -> CRM {CRM_NUMBER}")
    print(f"Mensaje  : {text}\n")

    failures = 0

    health_crm = bridge_health(BRIDGE_URL)
    health_user = bridge_health(BRIDGE_USER_URL)
    failures += not check("sesión del CRM conectada", health_crm.get("connected") is True,
                          str(health_crm.get("user")))
    failures += not check("sesión del usuario conectada", health_user.get("connected") is True,
                          str(health_user.get("user")))
    if health_crm.get("connected") and CRM_NUMBER not in str(health_crm.get("user", "")):
        failures += not check("la sesión del CRM corresponde al número del CRM", False,
                              f"sesión={health_crm.get('user')}")
    if health_user.get("connected") and USER_NUMBER not in str(health_user.get("user", "")):
        failures += not check("la sesión del usuario corresponde al número del usuario", False,
                              f"sesión={health_user.get('user')}")

    started = time.time()
    try:
        sent = send_via_bridge(BRIDGE_USER_URL, CRM_NUMBER, text)
    except httpx.HTTPError as exc:
        check("envío usuario -> CRM", False, str(exc))
        return 1
    failures += not check("mensaje enviado por la sesión del usuario",
                          bool(sent.get("ok")), f"id={sent.get('id')}")

    conversation, messages = wait_for_conversation(marker, args.timeout)
    if conversation is None:
        check("el CRM recibió el mensaje", False, f"sin conversación en {args.timeout:.0f}s")
        return 1
    failures += not check("el CRM registró la conversación", True,
                          f"id={conversation.id} estado={conversation.status}")

    inbound = [m for m in messages if m.direction == "entrante"]
    outbound = [m for m in messages if m.direction == "saliente"]
    failures += not check("mensaje entrante almacenado", bool(inbound))
    if inbound:
        last = inbound[-1]
        failures += not check("mensaje entrante clasificado por JEV",
                              bool(last.intent) and last.confidence is not None,
                              f"intención={last.intent} confianza={last.confidence}")
    failures += not check("el CRM generó respuesta saliente", bool(outbound))
    if outbound:
        failures += not check("la respuesta tiene texto", bool(outbound[-1].text),
                              outbound[-1].text[:80])

    with SessionLocal() as db:
        delivery = (
            db.query(ActionLog)
            .filter(ActionLog.conversation_id == conversation.id,
                    ActionLog.action == "enviar_respuesta")
            .order_by(ActionLog.id.desc())
            .first()
        )
        result = delivery.result if delivery is not None else {}
        failures += not check("la entrega por el puente quedó registrada como enviada",
                              bool(result.get("enviado")), str(result.get("detalle")))

    print()
    if failures:
        print(f"Prueba fallida: {failures} comprobaciones sin superar.")
        return 1
    print("Prueba superada: usuario -> WhatsApp -> CRM -> JEV/agente -> respuesta por el puente.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
