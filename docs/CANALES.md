# Canales externos

> Para usar WhatsApp sin la Cloud API de Meta (por ejemplo porque no llega el SMS de
> verificación), el CRM incluye el proveedor `baileys` (WhatsApp Web por QR):
> ver [`WHATSAPP_BAILEYS.md`](WHATSAPP_BAILEYS.md). El resto de este documento describe
> la integración con la API oficial de Meta y Gmail.

Los adaptadores de canal viven en `app/channels.py`. Cada uno traduce el payload real del
proveedor a un `InboundMessage` (campos `external_id`, `text`, `contact`, `channel`) y expone
`build_request(contact, text, context)` para construir la petición HTTP de salida sin
necesidad de red: esa separación permite verificar el contrato de cada proveedor en las
pruebas y con `scripts/check_channels.py --dry-run`.

| Canal | Proveedor | Entrada | Salida |
|---|---|---|---|
| `whatsapp` | WhatsApp Business Cloud API (Meta) | Webhook `POST /api/channels/whatsapp/webhook` | `POST https://graph.facebook.com/v20.0/{WHATSAPP_PHONE_ID}/messages` |
| `email` / `gmail` | Gmail API con push de Cloud Pub/Sub | Webhook `POST /api/channels/email/webhook` | `POST https://gmail.googleapis.com/gmail/v1/users/me/messages/send` |
| `web`, `instagram`, otros | Webhook genérico normalizado | Webhook `POST /api/channels/{canal}/webhook` | Sin envío configurado (`build_request` devuelve `None`) |

Todos los webhooks comparten el mismo hueco:

- `GET /api/channels/{canal}/webhook` — verificación del proveedor.
- `POST /api/channels/{canal}/webhook` — mensajes entrantes. Si `CHANNEL_WEBHOOK_TOKEN` está
  definido, la cabecera `X-Webhook-Token` debe coincidir con él; si no, el webhook es abierto.

---

## WhatsApp Cloud API (Meta)

### Flujo real

1. En el panel de Meta se registra el webhook apuntando a
   `https://<host>/api/channels/whatsapp/webhook` y se suscribe a los campos `messages`.
2. Meta verifica la suscripción con un `GET` con `hub.mode=subscribe`,
   `hub.verify_token` y `hub.challenge`. El adaptador responde con el `hub.challenge` cuando
   el token coincide con `WHATSAPP_VERIFY_TOKEN`; si no, devuelve `403`.
3. Cada mensaje entrante llega como `POST` con el cuerpo real de Meta:

```json
{
  "object": "whatsapp_business_account",
  "entry": [{"id": "...", "changes": [{"value": {
    "messaging_product": "whatsapp",
    "metadata": {"display_phone_number": "...", "phone_number_id": "..."},
    "contacts": [{"profile": {"name": "Sheena Nelson"}, "wa_id": "16505551234"}],
    "messages": [{"from": "16505551234", "id": "wamid.HBg...", "timestamp": "1749416383",
                  "type": "text", "text": {"body": "¿Dónde está mi pedido PED-1042?"}}]
  }, "field": "messages"}]}]
}
```

El adaptador extrae `external_id` = `messages[].id` (el `wamid`), `text` = `text.body`,
`contact.whatsapp` = `messages[].from` y `contact.name` = `contacts[].profile.name`.
Los fixtures `tests/fixtures/whatsapp_cloud_text.json` y
`tests/fixtures/whatsapp_cloud_status.json` reproducen esta forma literal.

4. Los **webhooks de estado** (mensajes salientes) llegan con `statuses[]` en lugar de
   `messages[]`. No contienen texto de cliente, así que el adaptador devuelve **cero**
   mensajes entrantes: hoy se descartan y no actualizan el estado de entrega en el CRM.

5. La salida usa la Graph API v20.0:

```http
POST /v20.0/{WHATSAPP_PHONE_ID}/messages
Authorization: Bearer {WHATSAPP_TOKEN}
Content-Type: application/json

{"messaging_product": "whatsapp", "to": "16505551234", "type": "text",
 "text": {"body": "¿Dónde está mi pedido PED-1042?"}}
```

El número destino sale de `contact.whatsapp` (o `contact.phone`) y se envía sin `+`.
Meta responde `{"messages": [{"id": "wamid..."}], ...}`; ese id es el que se registra en el
detalle de la entrega.

### Variables de entorno

| Variable | Obligatoria | Uso |
|---|---|---|
| `WHATSAPP_TOKEN` | Sí, para enviar | Token de acceso de la app de Meta |
| `WHATSAPP_PHONE_ID` | Sí, para enviar | `phone_number_id` del número de negocio |
| `WHATSAPP_VERIFY_TOKEN` | No (por defecto `crm-verify`) | Token de la verificación del webhook |
| `WHATSAPP_TEST_TO` | Solo para la comprobación en vivo | Número que recibe el mensaje de prueba |

### Probarlo

```bash
# Simulación: imprime método, URL, cabeceras sin token y cuerpo. Sin red.
python3 scripts/check_channels.py --dry-run

# En vivo: envía un mensaje real al número de WHATSAPP_TEST_TO y muestra el wamid devuelto.
WHATSAPP_TOKEN=... WHATSAPP_PHONE_ID=... WHATSAPP_TEST_TO=16505551234 \
  python3 scripts/check_channels.py
```

### Pendiente de WhatsApp

- Validar la firma `X-Hub-Signature-256` de las notificaciones de Meta (hoy el webhook solo
  se protege con `CHANNEL_WEBHOOK_TOKEN`).
- Persistir los `statuses[]` (`sent`, `delivered`, `read`, `failed`) para reflejar el estado
  real de entrega en la conversación.
- Identificar al usuario por `business-scoped user ID` (`contacts[].user_id`) en lugar del
  número, que Meta omite cuando el usuario tiene un *username*.
- Plantillas de mensaje: fuera de la ventana de 24 h, Meta exige plantillas aprobadas.
- Envío de multimedia (imágenes, audio, documentos) y mensajes interactivos.

---

## Gmail (Gmail API con push de Cloud Pub/Sub)

### Flujo real

1. Gmail no llama a la API del CRM: publica en un topic de Pub/Sub y la suscripción entrega
   un `POST` a `https://<host>/api/channels/email/webhook` con un `PubsubMessage`:

```json
{
  "message": {
    "data": "eyJlbWFpbEFkZHJlc3MiOiJzb3BvcnRlQGNybS1kZW1vLmNvbSIsImhpc3RvcnlJZCI6Ijk4NzY1NDMyMTAifQ==",
    "messageId": "2070443601311540",
    "publishTime": "2025-06-09T12:00:00.000Z"
  },
  "subscription": "projects/crm-demo/subscriptions/gmail-push"
}
```

`message.data` es base64url de `{"emailAddress": ..., "historyId": ...}`; el fixture
`tests/fixtures/gmail_pubsub.json` lo reproduce y `tests/test_channel_contracts.py` lo
decodifica y comprueba.

2. El adaptador recupera el último `historyId` procesado y consulta `users.me.history` con
   `historyTypes=messageAdded` y `startHistoryId=<historyId guardado>`. De la respuesta toma
   los ids de los mensajes añadidos —en `messagesAdded[].message.id` y en `messages[].id`,
   que es la forma real de un registro `History`— y descarga cada uno con
   `users.me.messages/{id}?format=full`, cuyo cuerpo real es:

```json
{
  "id": "18c1f2a3b4d5e6f7",
  "threadId": "18c1f2a3b4d5e6f7",
  "snippet": "Hola, ¿en qué estado está mi pedido PED-1042? ...",
  "payload": {
    "mimeType": "text/plain",
    "headers": [{"name": "From", "value": "Sheena Nelson <sheena.nelson@example.com>"},
                {"name": "Subject", "value": "Estado de mi pedido PED-1042"},
                {"name": "Message-ID", "value": "<CAF+abc123@mail.example.com>"}],
    "body": {"size": 96, "data": "SG9sYSwgwr9lbiBxdcOpIGVzdGFkbyBlc3TDoSB..."}
  }
}
```

`external_id` es la cabecera `Message-ID`, `text` es el cuerpo decodificado (o el `snippet`),
y el contacto se arma con `From` (nombre y correo). El fixture
`tests/fixtures/gmail_message_full.json` contiene ese payload.

El `startHistoryId` es **obligatorio** en `users.history.list` (sin él la API responde 400
`Missing/invalid parameter: startHistoryId`), así que el adaptador guarda el `historyId`
de cada respuesta en la tabla `channel_state` (clave `email` / `last_history_id`), enlazada a
la base de datos por `channels.bind_state_store()` al arrancar la API. Hay dos caminos:

- **Con `historyId` guardado**: `GET /users/me/history?historyTypes=messageAdded&startHistoryId=…`.
- **Sin `historyId` guardado (arranque en frío)**: no se llama a `history.list`; se hace una
  sincronización de respaldo con `GET /users/me/messages?q=in:inbox&maxResults=5` y se leen
  esos mensajes.
- **Si `history.list` responde 404** (el `historyId` es demasiado antiguo y el historial ya
  no está disponible) se recurre también a la sincronización de respaldo, como indica la
  documentación de Gmail.

Los errores HTTP (`raise_for_status()`) se registran con `logger.error` y el parseo devuelve
cero mensajes, sin romper el webhook.

3. La salida usa `users.messages.send`, cuyo cuerpo es un mensaje RFC822 codificado en
   base64url dentro de `raw`:

```http
POST /gmail/v1/users/me/messages/send
Authorization: Bearer {GMAIL_TOKEN}
Content-Type: application/json

{"raw": "VG86IGNsaWVudGVAZXhhbXBsZS5jb20KClN1YmplY3Q6IFJlc3B1ZXRhIGRlIHNvcG9ydGUK..."}
```

El MIME generado lleva `To:` y `Subject:` y, cuando el contexto trae `in_reply_to` o
`thread_id`, también `In-Reply-To:` y `References:` para que la respuesta seMantenga en el
mismo hilo. `thread_id` se envía además como `threadId` de la API de Gmail. La respuesta
`{"id": "18c1f2a3b4d5e6f7", "threadId": ...}` es el id que se registra en la entrega.

### Variables de entorno

| Variable | Obligatoria | Uso |
|---|---|---|
| `GMAIL_CLIENT_ID`, `GMAIL_CLIENT_SECRET`, `GMAIL_REFRESH_TOKEN` | Recomendado | OAuth con refresco automático del access token; ver `docs/GMAIL_SETUP.md` |
| `GMAIL_TOKEN` | Alternativa | Access token OAuth estático con *scope* `gmail.modify` (alternativa si no hay refresh) |
| `GMAIL_TOPIC` | Para `users.watch` | `projects/<proyecto>/topics/gmail-push` |
| `GMAIL_TEST_TO` | Solo para la comprobación en vivo | Correo que recibe el mensaje de prueba |

### Probarlo

```bash
# Simulación: imprime método, URL, cabeceras sin token, `raw` y el MIME decodificado.
python3 scripts/check_channels.py --dry-run

# En vivo: envía un correo real y muestra el id devuelto por Gmail.
GMAIL_TOKEN=... GMAIL_TEST_TO=cliente@example.com python3 scripts/check_channels.py
```

### Pendiente de Gmail

- Renovar el `watch` cada 7 días o menos (`scripts/gmail_oauth_setup.py --watch-only --topic ...`): la API de Gmail deja de entregar notificaciones.
- La sincronización de respaldo usa `q=in:inbox&maxResults=5`: al arrancar en frío se
  releen los últimos correos de la bandeja, no solo el que sirvió de aviso.
- Validar la autenticación de la suscripción push de Pub/Sub (token OIDC del suscriptor).
- Responder con `Cc`/`Bcc` y adjuntos; la plantilla actual solo admite `To` y cuerpo de texto.

---

## Webhook genérico

Payload normalizado que acepta el adaptador genérico (canales `web`, `instagram` y cualquier
otro nombre no registrado):

```json
{
  "external_id": "web-2025-06-09-0001",
  "text": "Hola, ¿en qué estado está mi pedido PED-1042?",
  "contact": {"name": "Sheena Nelson", "email": "sheena.nelson@example.com"}
}
```

También se admite `{"mensajes": [ ... ]}` con la misma forma por mensaje. Los mensajes sin
`external_id` o sin `text` se descartan. Este canal no tiene envío configurado:
`build_request` devuelve `None` y la respuesta se entrega por WebSocket en el CRM web.

### Variables de entorno

| Variable | Obligatoria | Uso |
|---|---|---|
| `CHANNEL_WEBHOOK_TOKEN` | No | Si se define, debe ir en la cabecera `X-Webhook-Token` |

---

## Comprobación en vivo

`scripts/check_channels.py` es la única herramienta que sale a Internet:

- `--dry-run` (por defecto) no hace ninguna llamada de red: imprime el método, la URL, las
  cabeceras con `Authorization` redactada y el cuerpo de cada canal. Devuelve `0`.
- Sin `--dry-run` envía de verdad a los destinatarios de prueba y muestra el id de mensaje que
  devolvió el proveedor o el error textual. Devuelve `1` si a algún canal le faltan variables
  o si el proveedor rechaza el envío; en ese caso no se envía nada por ese canal.
- Los tokens nunca se imprimen.

```bash
python3 scripts/check_channels.py --dry-run          # 0
python3 scripts/check_channels.py                     # 1 si faltan credenciales
WHATSAPP_TOKEN=... WHATSAPP_PHONE_ID=... WHATSAPP_TEST_TO=... \
GMAIL_TOKEN=... GMAIL_TEST_TO=... \
  python3 scripts/check_channels.py                   # envío real
```

Las pruebas de contrato viven en `tests/test_channel_contracts.py` y corren sin red ni
credenciales: comprueban el parseo de los payloads reales y la forma exacta de la petición
de salida de cada proveedor.
