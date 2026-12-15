# WhatsApp con Baileys (WhatsApp Web por QR)

El adaptador de WhatsApp soporta dos proveedores:

| `WHATSAPP_PROVIDER` | Transporte | Credenciales |
| --- | --- | --- |
| `meta` (por defecto) | WhatsApp Business Cloud API | `WHATSAPP_TOKEN`, `WHATSAPP_PHONE_ID`, `WHATSAPP_VERIFY_TOKEN` y webhook HTTPS |
| `baileys` | WhatsApp Web (multi-dispositivo) mediante un puente Node.js local | Ninguna: se vincula escaneando un QR |

Se añadió `baileys` porque la verificación por SMS de Meta nunca llegó y sin ella no se puede activar
la Cloud API. Baileys usa el protocolo de WhatsApp Web: el CRM se vincula como un dispositivo más
del número, igual que WhatsApp Web o WhatsApp Desktop.

## Cómo funciona

```
WhatsApp (teléfono)
   │  mensajes entrantes
   ▼
whatsapp-bridge  (Node.js, :8091)
   │  POST /api/channels/whatsapp/webhook  {external_id, text, contact}
   ▼
CRM (API :8000) → cola Redis → worker → JEV + agentes → respuesta
   │  POST http://127.0.0.1:8091/send  {to, text}
   ▼
whatsapp-bridge → WhatsApp (teléfono del cliente)
```

- **Entrada**: el puente escucha `messages.upsert` de Baileys, ignora mensajes propios, grupos y
  estados, y reenvía cada texto al webhook `whatsapp` del CRM con el payload normalizado (el mismo
  que acepta `GenericAdapter`). La deduplicación la hace el CRM con `external_id` (el id del mensaje
  de WhatsApp).
- **Salida**: `app/channels.py::WhatsAppAdapter.build_request` apunta al puente cuando
  `WHATSAPP_PROVIDER=baileys`; el `WebSocketManager` y la bandeja humana entregan por ese camino.
- **Sesión**: las credenciales de Baileys se guardan en `data/whatsapp_auth/` (ignorado por git).
  Mientras exista esa carpeta no hace falta volver a escanear el QR.

## Puesta en marcha

```bash
cd whatsapp-bridge
npm install            # @whiskeysockets/baileys, pino, qrcode, qrcode-terminal
npm start              # escucha en 127.0.0.1:8091
```

Abrir <http://127.0.0.1:8091/> en el navegador (o mirar el QR en la terminal) y escanearlo desde
el teléfono: **WhatsApp → Dispositivos vinculados → Vincular dispositivo**.

El puente expone:

| Método | Ruta | Descripción |
| --- | --- | --- |
| GET | `/health` | `{ok, connected, user, qr_available}` |
| GET | `/qr` | Último QR de vinculación como texto (JSON) |
| GET | `/qr.png` | Último QR como imagen PNG |
| GET | `/` | Página mínima con el QR para escanear desde el navegador |
| POST | `/send` | `{to, text}`: envía por WhatsApp Web; `to` es número o JID |

Variables del puente:

| Variable | Por defecto | Uso |
| --- | --- | --- |
| `BRIDGE_PORT` | `8091` | Puerto HTTP local |
| `BRIDGE_HOST` | `127.0.0.1` | Interfaz de escucha |
| `BRIDGE_AUTH_DIR` | `../data/whatsapp_auth` | Credenciales de la sesión |
| `BRIDGE_TOKEN` | vacío | Si se define, `/send` exige `Authorization: Bearer <token>` |
| `CRM_URL` | `http://127.0.0.1:8000` | Base del CRM para reenviar entrantes |
| `CHANNEL_WEBHOOK_TOKEN` | vacío | Si se define, se envía como `X-Webhook-Token` al CRM |

## Configurar el CRM

```bash
export WHATSAPP_PROVIDER=baileys
export WHATSAPP_BRIDGE_URL=http://127.0.0.1:8091
# opcional: export WHATSAPP_BRIDGE_TOKEN=secreto
```

Reiniciar la API y el worker para que tomen las variables. `GET /api/health` debe mostrar:

```json
"whatsapp": {"proveedor": "baileys", "bridge": "http://127.0.0.1:8091"}
```

## Comprobación

```bash
# Ver la petición que se haría al puente (sin red ni envío)
WHATSAPP_PROVIDER=baileys WHATSAPP_TEST_TO=525512345678 \
  python3 scripts/check_channels.py --dry-run

# Envío real (con el puente conectado y un número que pueda recibir)
WHATSAPP_PROVIDER=baileys WHATSAPP_TEST_TO=525512345678 \
  python3 scripts/check_channels.py
```

También se puede abrir la **Ventana de chat** del CRM o responder desde la **Bandeja humana**: si el
contacto tiene `whatsapp`, la respuesta sale por el puente.

## Limitaciones y avisos

- **Protocolo no oficial**: Baileys usa el protocolo de WhatsApp Web, no la API de Meta. Cambios de
  WhatsApp pueden romperlo y existe riesgo de bloqueo del número; se recomienda un número dedicado
  para el CRM y no usarlo con la cuenta principal.
- **Solo texto**: los mensajes con imagen, audio, documento o sticker sin texto se ignoran; el
  adaptador no los persiste.
- **Sin acuses de entrega**: los `statuses` (sent/delivered/read) no se registran.
- **Sin grupos ni difusiones**: solo chats individuales (`@s.whatsapp.net`).
- **Sesión**: si se cierra sesión desde el teléfono, borrar `data/whatsapp_auth/` y volver a
  escanear el QR; el puente avisa en la terminal cuando la sesión se cierra.
- **Doble instancia**: ejecutar un solo puente por número; dos sesiones simultáneas del mismo
  número pueden desconectarse entre sí.

## Pruebas automáticas

`tests/test_whatsapp_baileys.py` cubre la construcción de la petición al puente, el token
opcional, el envío (con `httpx.request` simulado), el parseo del payload normalizado y el provider
expuesto. La Cloud API de Meta sigue cubierta en `tests/test_channel_contracts.py`.
