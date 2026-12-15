"""Autorización OAuth de Gmail y registro del watch de Pub/Sub.

Flujo de aplicación de escritorio (Desktop app) con callback en 127.0.0.1:
1. Abre la URL de consentimiento de Google (permiso gmail.modify).
2. Recibe el código en el callback local y lo canjea por access_token + refresh_token.
3. Guarda el token en `data/gmail/token.json` (permisos 600).
4. Si se indica `--topic`, llama a `users.watch` para que Gmail publique las
   notificaciones en el topic de Cloud Pub/Sub y guarda el historyId inicial.

Ejemplos:
    python3 scripts/gmail_oauth_setup.py \
        --credentials data/gmail/credentials.json \
        --topic projects/crm-inteligente-2026/topics/gmail-push

    # Renovar el watch (caduca cada 7 días) sin volver a autorizar:
    python3 scripts/gmail_oauth_setup.py --watch-only \
        --topic projects/crm-inteligente-2026/topics/gmail-push
"""
from __future__ import annotations

import argparse
import http.server
import json
import os
import secrets
import sys
import threading
import time
import urllib.parse
import webbrowser
from pathlib import Path

import httpx

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
GMAIL_API = "https://gmail.googleapis.com/gmail/v1"
SCOPE = "https://www.googleapis.com/auth/gmail.modify"
DEFAULT_TOKEN_FILE = Path("data/gmail/token.json")


class _CallbackHandler(http.server.BaseHTTPRequestHandler):
    result: dict = {}

    def do_GET(self) -> None:  # noqa: N802
        query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
        self.result["code"] = (query.get("code") or [""])[0]
        self.result["error"] = (query.get("error") or [""])[0]
        self.result["state"] = (query.get("state") or [""])[0]
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        self.wfile.write(
            "<html><body style='font-family:sans-serif;padding:2rem'>"
            "<h2>Autorización recibida</h2><p>Ya puedes cerrar esta ventana y volver a la terminal.</p>"
            "</body></html>".encode()
        )

    def log_message(self, format: str, *args) -> None:  # noqa: A002
        return


def _load_client(path: Path) -> tuple[str, str]:
    data = json.loads(path.read_text(encoding="utf-8"))
    block = data.get("installed") or data.get("web") or data
    client_id = block.get("client_id", "")
    client_secret = block.get("client_secret", "")
    if not client_id or not client_secret:
        raise SystemExit(f"{path} no contiene client_id/client_secret (¿es un OAuth client JSON?)")
    return client_id, client_secret


def _authorize(client_id: str, client_secret: str, port: int, open_browser: bool,
               login_hint: str = "", wait_seconds: int = 600) -> dict:
    redirect_uri = f"http://127.0.0.1:{port}/"
    state = secrets.token_urlsafe(16)
    params = {
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": SCOPE,
        "access_type": "offline",
        "prompt": "consent",
        "state": state,
    }
    if login_hint:
        params["login_hint"] = login_hint
    url = f"{AUTH_URL}?{urllib.parse.urlencode(params)}"
    print("1) Abre esta URL en el navegador y acepta el permiso de Gmail:\n")
    print(url)
    print("\nEsperando el callback en", redirect_uri, "...")
    if open_browser:
        try:
            webbrowser.open(url)
        except Exception:
            pass

    _CallbackHandler.result = {}
    server = http.server.HTTPServer(("127.0.0.1", port), _CallbackHandler)
    server.timeout = wait_seconds
    thread = threading.Thread(target=server.handle_request, daemon=True)
    thread.start()
    thread.join(timeout=wait_seconds)
    server.server_close()
    result = _CallbackHandler.result
    if not result.get("code"):
        raise SystemExit(f"No se recibió el código de autorización ({result.get('error') or 'sin respuesta'})")
    if result.get("state") != state:
        raise SystemExit("El parámetro state no coincide; reintenta la autorización")

    response = httpx.post(TOKEN_URL, data={
        "client_id": client_id,
        "client_secret": client_secret,
        "code": result["code"],
        "grant_type": "authorization_code",
        "redirect_uri": redirect_uri,
    }, timeout=20)
    if response.status_code >= 400:
        raise SystemExit(f"Error al canjear el código: {response.status_code} {response.text[:300]}")
    payload = response.json()
    if not payload.get("refresh_token"):
        raise SystemExit("Google no devolvió refresh_token (revoca el acceso en tu cuenta y reintenta con prompt=consent)")
    return {
        "client_id": client_id,
        "client_secret": client_secret,
        "access_token": payload.get("access_token", ""),
        "refresh_token": payload["refresh_token"],
        "expires_at": int(time.time()) + int(payload.get("expires_in", 3500)),
    }


def _access_token(token_data: dict) -> str:
    if token_data.get("access_token") and token_data.get("expires_at", 0) > time.time() + 60:
        return token_data["access_token"]
    response = httpx.post(TOKEN_URL, data={
        "client_id": token_data.get("client_id", ""),
        "client_secret": token_data.get("client_secret", ""),
        "refresh_token": token_data.get("refresh_token", ""),
        "grant_type": "refresh_token",
    }, timeout=20)
    if response.status_code >= 400:
        raise SystemExit(f"No se pudo renovar el token: {response.status_code} {response.text[:300]}")
    payload = response.json()
    token_data["access_token"] = payload.get("access_token", "")
    token_data["expires_at"] = int(time.time()) + int(payload.get("expires_in", 3500))
    return token_data["access_token"]


def _parse_labels(raw: str) -> list[str]:
    return [item.strip().upper() for item in (raw or "").split(",") if item.strip()]


def _watch(token_data: dict, topic: str, labels: list[str] | None = None) -> dict:
    response = httpx.post(
        f"{GMAIL_API}/users/me/watch",
        headers={"Authorization": f"Bearer {_access_token(token_data)}"},
        json={"topicName": topic, "labelIds": labels or ["INBOX"],
              "labelFilterBehavior": "INCLUDE"},
        timeout=20,
    )
    if response.status_code >= 400:
        raise SystemExit(f"users.watch falló: {response.status_code} {response.text[:400]}")
    return response.json()


def main() -> int:
    parser = argparse.ArgumentParser(description="Autoriza Gmail y registra users.watch para Pub/Sub")
    parser.add_argument("--credentials", default="data/gmail/credentials.json",
                        help="JSON del OAuth client (Desktop app)")
    parser.add_argument("--token-file", default=str(DEFAULT_TOKEN_FILE),
                        help="Dónde guardar el token (por defecto data/gmail/token.json)")
    parser.add_argument("--topic", default=os.getenv("GMAIL_TOPIC", ""),
                        help="projects/<proyecto>/topics/gmail-push")
    parser.add_argument("--port", type=int, default=8765, help="Puerto local del callback OAuth")
    parser.add_argument("--open", action="store_true", help="Abrir la URL en el navegador automáticamente")
    parser.add_argument("--login-hint", default="", help="Correo para preseleccionar la cuenta de Google")
    parser.add_argument("--timeout", type=int, default=600, help="Segundos de espera del callback OAuth")
    parser.add_argument("--watch-only", action="store_true",
                        help="No hace OAuth: usa el token guardado y solo ejecuta users.watch")
    parser.add_argument("--labels", default="",
                        help="Etiquetas a vigilar separadas por coma (por defecto INBOX; p. ej. INBOX,SPAM)")
    args = parser.parse_args()

    token_path = Path(args.token_file)
    token_path.parent.mkdir(parents=True, exist_ok=True)

    if args.watch_only:
        if not token_path.exists():
            raise SystemExit(f"No existe {token_path}; ejecuta primero la autorización OAuth")
        token_data = json.loads(token_path.read_text(encoding="utf-8"))
    else:
        credentials_path = Path(args.credentials)
        if not credentials_path.exists():
            raise SystemExit(
                f"No existe {credentials_path}. Crea un OAuth client de tipo Desktop app en "
                "Google Cloud Console y descarga el JSON a esa ruta (ver docs/GMAIL_SETUP.md)."
            )
        client_id, client_secret = _load_client(credentials_path)
        token_data = _authorize(client_id, client_secret, args.port, args.open, args.login_hint, args.timeout)

    if args.labels:
        watch_labels = _parse_labels(args.labels)
    elif token_data.get("watch_labels"):
        watch_labels = list(token_data["watch_labels"])
    elif os.getenv("GMAIL_WATCH_LABELS"):
        watch_labels = _parse_labels(os.getenv("GMAIL_WATCH_LABELS", ""))
    else:
        watch_labels = ["INBOX"]

    if args.topic:
        result = _watch(token_data, args.topic, watch_labels)
        token_data["topic"] = args.topic
        token_data["watch_labels"] = watch_labels
        token_data["history_id"] = result.get("historyId", "")
        token_data["watch_expiration"] = result.get("expiration", "")
        print(f"watch registrado: labels={','.join(watch_labels)} historyId={token_data['history_id']} "
              f"expira={token_data['watch_expiration']} (renovar con --watch-only cada día)")
    else:
        print("Sin --topic: no se llamó a users.watch (puedes hacerlo luego con --watch-only --topic ...)")

    token_path.write_text(json.dumps(token_data, indent=2), encoding="utf-8")
    try:
        os.chmod(token_path, 0o600)
    except OSError:
        pass
    print(f"\ntoken guardado en {token_path}")

    if not args.watch_only:
        client_id = token_data.get("client_id", "")
        client_secret = token_data.get("client_secret", "")
        print("\nVariables para el CRM (expórtalas en el entorno de crm-server y crm-worker):")
        print(f"export GMAIL_CLIENT_ID='{client_id}'")
        print(f"export GMAIL_CLIENT_SECRET='{client_secret}'")
        print(f"export GMAIL_REFRESH_TOKEN='{token_data.get('refresh_token', '')}'")
        if args.topic:
            print(f"export GMAIL_TOPIC='{args.topic}'")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
