"""Puente de sondeo de Pub/Sub para Gmail (alternativa a Pub/Sub Push).

Cuando el CRM no tiene una URL HTTPS pública, en lugar de una suscripción Push se usa una
suscripción Pull: este script lee los mensajes de Pub/Sub con `gcloud` y reenvía el mismo
payload que enviaría Pub/Sub al webhook `/api/channels/email/webhook` del CRM.

Uso:
    python3 scripts/gmail_pull_bridge.py --once
    python3 scripts/gmail_pull_bridge.py --interval 5

Variables/opciones:
    --project     proyecto de GCP (por defecto crm-inteligente-2026)
    --sub         suscripción Pull (por defecto gmail-push-sub)
    --crm-url     URL base del CRM (por defecto http://127.0.0.1:8000)
    --once        procesa un lote y termina
    --dry-run     imprime los payloads sin reenviarlos ni confirmarlos
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import httpx


def _gcloud() -> str:
    candidates = [
        os.getenv("GCLOUD_BIN", ""),
        shutil.which("gcloud") or "",
        str(Path.home() / "google-cloud-sdk" / "bin" / "gcloud"),
    ]
    for candidate in candidates:
        if candidate and Path(candidate).exists():
            return candidate
    raise SystemExit("No se encontró gcloud. Define GCLOUD_BIN o instala Google Cloud CLI.")


def _encode_data(message: dict) -> dict:
    """Normaliza message.data a base64url, que es lo que espera el webhook del CRM."""
    data = str(message.get("data") or "")
    if data.startswith("{"):
        data = base64.urlsafe_b64encode(data.encode()).decode().rstrip("=")
    return {
        "data": data,
        "messageId": message.get("messageId", ""),
        "publishTime": message.get("publishTime", ""),
    }


def pull_once(gcloud: str, project: str, sub: str, limit: int) -> list[dict]:
    result = subprocess.run(
        [gcloud, "pubsub", "subscriptions", "pull", sub,
         "--project", project, "--limit", str(limit), "--format=json"],
        capture_output=True, text=True, timeout=90,
    )
    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip().splitlines()
        raise RuntimeError("gcloud pull falló: " + (" | ".join(detail[-3:]) if detail else "sin detalle"))
    output = (result.stdout or "").strip()
    if not output:
        return []
    try:
        data = json.loads(output)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"salida de gcloud no es JSON: {output[:200]}") from exc
    return data if isinstance(data, list) else [data]


def ack(gcloud: str, project: str, sub: str, ack_ids: list[str]) -> None:
    if not ack_ids:
        return
    subprocess.run(
        [gcloud, "pubsub", "subscriptions", "ack", sub, *ack_ids, "--project", project],
        capture_output=True, text=True, timeout=60,
    )


def forward(payload: dict, crm_url: str, webhook_token: str) -> bool:
    headers = {"Content-Type": "application/json"}
    if webhook_token:
        headers["X-Webhook-Token"] = webhook_token
    try:
        response = httpx.post(f"{crm_url.rstrip('/')}/api/channels/email/webhook",
                              headers=headers, json=payload, timeout=60)
        if response.status_code >= 300:
            print(f"[pull] CRM respondió HTTP {response.status_code}: {response.text[:200]}")
            return False
        return True
    except httpx.HTTPError as exc:
        print(f"[pull] error al reenviar al CRM: {exc}")
        return False


def run_round(gcloud: str, project: str, sub: str, crm_url: str, webhook_token: str,
              limit: int, dry_run: bool) -> int:
    items = pull_once(gcloud, project, sub, limit)
    if not items:
        return 0
    ack_ids: list[str] = []
    processed = 0
    for item in items:
        message = item.get("message") or {}
        payload = {
            "message": _encode_data(message),
            "subscription": item.get("subscription", f"projects/{project}/subscriptions/{sub}"),
        }
        if dry_run:
            raw = payload["message"]["data"]
            decoded = ""
            try:
                decoded = base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4)).decode(errors="replace")
            except Exception:
                decoded = "(no decodificable)"
            print(f"[dry-run] {payload['message']['messageId']}: {decoded[:160]}")
            processed += 1
            continue
        if forward(payload, crm_url, webhook_token):
            if item.get("ackId"):
                ack_ids.append(item["ackId"])
            processed += 1
            print(f"[pull] notificación {payload['message']['messageId']} reenviada y confirmada")
        else:
            print(f"[pull] notificación {payload['message']['messageId']} NO confirmada (se reintentará)")
    if ack_ids:
        ack(gcloud, project, sub, ack_ids)
    return processed


def main() -> int:
    parser = argparse.ArgumentParser(description="Puente Pull de Pub/Sub para Gmail")
    parser.add_argument("--project", default=os.getenv("GCLOUD_PROJECT", "crm-inteligente-2026"))
    parser.add_argument("--sub", default=os.getenv("GMAIL_SUB", "gmail-push-sub"))
    parser.add_argument("--crm-url", default=os.getenv("CRM_URL", "http://127.0.0.1:8000"))
    parser.add_argument("--limit", type=int, default=10)
    parser.add_argument("--interval", type=float, default=5.0)
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    gcloud = _gcloud()
    webhook_token = os.getenv("CHANNEL_WEBHOOK_TOKEN", "")
    while True:
        try:
            run_round(gcloud, args.project, args.sub, args.crm_url, webhook_token,
                      args.limit, args.dry_run)
        except Exception as exc:
            print(f"[pull] error: {exc}", file=sys.stderr)
        if args.once:
            return 0
        time.sleep(args.interval)


if __name__ == "__main__":
    raise SystemExit(main())
