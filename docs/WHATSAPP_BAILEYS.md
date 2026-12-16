# WhatsApp con Baileys (puente local por QR)

El CRM usa [Baileys](https://github.com/WhiskeySockets/Baileys) para hablar por WhatsApp sin
cuenta de Meta ni SMS: se vincula un teléfono escaneando un QR y el puente expone un HTTP local
que el CRM usa para enviar y recibir.

## Dos sesiones: CRM y usuario

Una sesión de Baileys corresponde a **un único número de WhatsApp**. Para poder demostrar el
flujo completo sin depender de un teléfono físico en la mesa, el repositorio contempla dos
procesos del mismo script:

| Proceso | Puerto | Credenciales | Rol |
| --- | --- | --- | --- |
| `wa-bridge` | 8091 | `data/whatsapp_auth/` | **CRM**: recibe lo que escriben los clientes y envía las respuestas desde su número |
| `wa-bridge-user` | 8092 | `data/whatsapp_auth_user/` | **Usuario simulado**: envía mensajes al CRM; no reenvía nada al CRM |

Con la sesión del usuario configurada con `BRIDGE_FORWARD=0` y `BRIDGE_IGNORE_FROM=<número del
CRM>`, las respuestas que el CRM envía al usuario **no** se reenvían al webhook del CRM; sin esas
protecciones el usuario realimentaría al CRM con su propia respuesta y el sistema entraría en
un bucle de mensajes.

### Puesta en marcha

```bash
# Sesión del CRM (número que responde)
cd whatsapp-bridge
BRIDGE_PORT=8091 BRIDGE_HOST=127.0.0.1 CRM_URL=http://127.0.0.1:8000 node index.js

# Sesión del usuario (número que pregunta), otro directorio de credenciales
BRIDGE_PORT=8092 BRIDGE_HOST=127.0.0.1 \
BRIDGE_AUTH_DIR=../data/whatsapp_auth_user \
BRIDGE_FORWARD=0 BRIDGE_IGNORE_FROM=<número_del_crm> \
CRM_URL=http://127.0.0.1:8000 node index.js
```

En cada caso: WhatsApp → **Dispositivos vinculados** → **Vincular un dispositivo** → escanear el
QR (`http://127.0.0.1:<puerto>/` lo muestra y se refresca solo).

### Configuración del CRM

```bash
WHATSAPP_PROVIDER=baileys
WHATSAPP_BRIDGE_URL=http://127.0.0.1:8091   # siempre la sesión del CRM
WHATSAPP_BRIDGE_TOKEN=                      # opcional: exige Authorization en /send
```

`/api/health` informa `whatsapp.proveedor` y `whatsapp.bridge`.

## API del puente

| Método | Ruta | Descripción |
| --- | --- | --- |
| `GET` | `/health` | Estado de la sesión (`connected`, `user`, `qr_available`) |
| `GET` | `/qr` | Último QR en texto |
| `GET` | `/qr.png` | Último QR como imagen |
| `POST` | `/send` | Envía `{to, text}`; `to` en dígitos o JID. Respuesta `{ok, id, to}` |
| `POST` | (interno) | El puente reenvía los entrantes a `POST /api/channels/whatsapp/webhook` del CRM |

Variables de entorno: `BRIDGE_PORT`, `BRIDGE_HOST`, `BRIDGE_AUTH_DIR`, `BRIDGE_TOKEN`,
`BRIDGE_FORWARD`, `BRIDGE_IGNORE_FROM`, `CRM_URL`, `CHANNEL_WEBHOOK_TOKEN`, `BRIDGE_LOG_LEVEL`.

## Flujo de una consulta

```mermaid
sequenceDiagram
    participant U as Usuario (63140303)
    participant B1 as wa-bridge (8091, CRM)
    participant A as API CRM
    participant W as crm-worker
    participant B2 as wa-bridge-user (8092)

    U->>B1: WhatsApp al CRM (63140302)
    B1->>A: POST /api/channels/whatsapp/webhook
    A->>W: trabajo en la cola Redis
    W->>W: JEV (Clef) + agente ejecutor
    W->>B1: POST /send (respuesta)
    B1->>U: respuesta de WhatsApp
    B1-->>B2: llega a la sesión del usuario (no se reenvía)
```

## Comprobación end-to-end

Con las dos sesiones conectadas y el CRM levantado:

```bash
DATABASE_URL=postgresql+psycopg://postgres:crm@localhost:5432/crm \
  python3 scripts/check_whatsapp_e2e.py --timeout 90
```

El script envía un WhatsApp desde la sesión del usuario al número del CRM y comprueba que:
las dos sesiones están conectadas, el CRM registra el mensaje entrante, JEV lo clasifica, el
agente genera respuesta y la entrega por el puente queda registrada como enviada.

Como prueba de integración de pytest (usa la base real):

```bash
CRM_INFRA=1 DATABASE_URL=postgresql+psycopg://postgres:crm@localhost:5432/crm \
  REDIS_URL=redis://localhost:6379/0 python3 -m pytest tests/test_whatsapp_e2e.py
```

## Notas y límites

- WhatsApp Web puede cerrar la sesión (`code 515`): el puente reconecta solo; si aparece
  `loggedOut` hay que volver a escanear el QR.
- El puente fija presencia "disponible" y sincroniza el historial al conectar: sin eso WhatsApp
  no empuja las notificaciones de mensajes al dispositivo vinculado y el CRM no recibe nada.
- WhatsApp entrega los chats con JID de identidad ligada (`…@lid`). El puente resuelve esa
  identidad al número real (mapeo que Baileys persiste en el directorio de credenciales) para
  poder mostrar el contacto y dirigir la respuesta.
- Las respuestas salen desde el número vinculado; no hay plantillas aprobadas de Meta.
- El puente es un proceso local: en producción iría detrás de una URL HTTPS (como el webhook de
  Pub/Sub de Gmail) o dentro de la misma red del CRM.
