# Reglas de negocio

Reglas verificables del CRM. Cada regla indica su implementación para poder comprobarla.

## Escalado a humano

Función `jev.escalation_policy` en `app/jev.py`. Se escala si se cumple cualquiera de:

1. `confidence < ESCALATION_CONFIDENCE` (por defecto `0.62`).
2. `intent in {queja, cancelacion, dato_sensible, solicita_humano}`.
3. `agente_sugerido == "humano"`.
4. `requiere_autorizacion == True`.
5. Con motor Clef: `probabilidad_escalado >= CLEF_ESCALATION_PROBABILITY` (por defecto `0.7`),
   además de las anteriores si no se cumple el umbral de probabilidad.

Umbrales: `0.62` para confianza de la intención y `0.7` para la probabilidad de escalado
(`noul`). El barrido sobre las 40 muestras etiquetadas sitúa el segundo en una meseta entre
0.65 y 0.95 (precisión 0.80, recall 1.00, accuracy 0.85).

## Motor de clasificación (JEV)

`app/jev.py::classify` usa el motor indicado por `JEV_ENGINE`, de forma independiente de
`AGENT_ENGINE` (que rige a los agentes):

1. `clef`: preguntas tipadas mediante `app/jev_client.py` (API Jev/SystemOne).
2. `opencode` / `openai`: `llm_provider.complete_json(..., engine=settings.jev_engine)`.
3. `heuristico`: reglas deterministas; también es el respaldo si el motor falla, marcado con
   `source=fallback_heuristico` y nunca presentado como JEV.

Verificado por `test_jev_uses_jev_engine_even_if_agents_use_another`: con
`JEV_ENGINE=opencode` y `AGENT_ENGINE=openai`, la llamada al proveedor recibe
`engine="opencode"` y el resultado queda con `source="opencode"`.

## Enrutado por agente sugerido


`orchestrator.process_inbound` usa `classification.agente_sugerido` si está en
`{ejecutor, soporte, ventas}`; en caso contrario usa `soporte`. El agente elegido determina
las herramientas disponibles (ver `app/agents.py`):

- `ejecutor`: consultar_pedido, actualizar_contacto, crear_solicitud, consultar_solicitud,
  consultar_erp, consultar_envio, generar_pago.
- `soporte`: crear_solicitud, consultar_base_conocimiento.
- `ventas`: consultar_base_conocimiento, registrar_oportunidad, sincronizar_crm_externo.

Si el agente solicita escalado (`result.escalate`), se abre un ticket y la conversación pasa a
`escalada`.

## Identidad y consolidación de contactos

Implementado en `app/identity.py` (`resolve`, `merge_details`) e invocado en
`main.find_or_create_contact`. Orden de decisión:

1. **Identificador exacto** (correo en minúsculas, WhatsApp o teléfono en dígitos): devuelve ese
   contacto con `mode=identificador`, confianza `1.0`.
2. **Teléfono con formato distinto** (mismo número con prefijo diferente): se comparan los
   últimos 8 dígitos; si coincide una única ficha y no hay conflictos, `mode=identificador`,
   confianza `0.9`.
3. **Detalles del cliente**: se normaliza el nombre (sin tildes, sin títulos como *sr/sra/dr*,
   tokens ordenados; mínimo 2 tokens). Si coincide con **una sola** ficha y ningún dato entra en
   conflicto (correo, WhatsApp o teléfono distintos), se reutiliza (`mode=detalles`) con
   confianza `min(score, 0.95)`. Puntuación: nombre `+0.5`, empresa `+0.3`, correo/WhatsApp/
   teléfono `+0.4`.
4. **Nombre ambiguo** (varias fichas con ese nombre normalizado) o **conflicto de datos**:
   se crea un contacto nuevo (`mode=nuevo`). Es preferible duplicar antes que mezclar clientes.

Al unir o reutilizar se completan los campos vacíos (correo, WhatsApp, teléfono, empresa) y se
añade el canal al arreglo `contacts.channels`; la última decisión se guarda en
`contacts.identity_confidence` y se agrega una entrada a `contacts.identity_details` (máximo 10:
modo, confianza, motivos, canal).

## Mensajes que no son consulta ni reclamo

Con `tipo_solicitud == "no_consulta"` (spam, publicidad no solicitada, phishing, avisos
automáticos o contenido sin solicitud concreta) el orquestador **no responde ni escala**: guarda
el mensaje con su clasificación, registra `no_consulta_sin_respuesta` en la auditoría y, si la
conversación no tenía mensajes previos, la deja en `cerrada`. La intención de JEV no se amplía
con una categoría `spam`; lo que determina la ausencia de respuesta es el tipo de solicitud.
Prueba: `test_spam_content_is_not_a_query_nor_complaint_and_gets_no_reply`.

## Herramientas externas simuladas

Las integraciones con ERP, transportadora, pasarela de pago y CRM externo están **simuladas**
(sin credenciales de terceros) y son deterministas (mismo argumento → misma respuesta):

| Herramienta | Origen declarado | Reglas |
| --- | --- | --- |
| `consultar_erp` | `erp-simulado` | Exige `producto`; devuelve SKU, precio y stock derivados de un hash |
| `consultar_envio` | `transportadora-simulada` | Simula número, estado y ETA a partir del código/referencia |
| `generar_pago` | `pasarela-simulada` | Exige `monto > 0`; devuelve enlace `https://pagos.simulado.local/p/<token>` |
| `sincronizar_crm_externo` | `externo-simulado` | Registra en el pipeline externo simulado y guarda `opportunities.external_id` (`OPP-…`) |

Cada respuesta incluye su origen (`fuente`/`sistema`) para no confundir un dato simulado con uno
real. `registrar_oportunidad` del agente de ventas también sincroniza con el pipeline externo
simulado; si el contacto ya tiene oportunidad, reutiliza esa. Pruebas:
`tests/test_agents_mock.py`.

## Idempotencia por external_id

Columna `messages.external_id` es única y nullable. `process_inbound` comprueba antes de
procesar: si ya existe un mensaje con ese `external_id`, devuelve
`{"duplicate": True, "external_id": ...}` sin crear nada ni clasificar. Cubre reenvíos de
proveedores (webhooks).

## Aislamiento de pedidos por contacto

La herramienta `consultar_pedido` solo devuelve el pedido si `order.contact_id == conversation.contact_id`.
En caso contrario devuelve `{"ok": False, "error": "pedido_no_encontrado_o_no_pertenece"}`.
Prueba: `test_agent_cannot_read_another_contact_order`.

## Campos permitidos para actualizar contacto

La herramienta `actualizar_contacto` acepta únicamente los alias definidos en `CONTACT_FIELDS`
de `app/agents.py`:

- `email`, `correo` -> `email` (validado con `EMAIL_RE`).
- `telefono`, `celular` -> `phone`.
- `whatsapp` -> `whatsapp`.
- `empresa`, `compania` -> `company`.

Cualquier otro campo devuelve `{"ok": False, "error": "campo_no_permitido:..."}`. Un valor
vacío devuelve `{"ok": False, "error": "valor_requerido"}`.

## Estados de ticket y conversación

Conversación (`conversations.status`): `abierta`, `escalada`, `cerrada`.

- Al escalar: `status = "escalada"`, `assigned_to = ticket.assignee_id`.
- Al responder humano: `status = "abierta"`, `assigned_to = user.id`.
- Al resolver: `status = "cerrada"`, `satisfaction` opcional (1-5).

Ticket (`tickets.status`): `pendiente`, `en_atencion`, `resuelto`.

- Al crear: `pendiente`.
- Al asignar o responder: `en_atencion`.
- Al resolver: `resuelto`, `resolved_at` fijado. No se puede responder un ticket `resuelto`
  (error 409).

## Prioridad, SLA y cola humana

Implementado en `app/tickets.py` y conectado en `app/orchestrator.py` al escalar:

- **Prioridad** (`priority_for`): se usa la prioridad válida del clasificador (`alta`, `media`,
  `baja`); si no, se deriva de la intención: `queja`, `dato_sensible` y `solicita_humano` →
  `alta`; `cancelacion`, `cotizacion`, `soporte_tecnico` y `consulta_pedido` → `media`; el
  resto → `baja`.
- **SLA** (`open_ticket`, `sla_minutes`): al abrir el ticket se fija
  `sla_due_at = now() + sla_minutes(priority)` con `SLA_MINUTOS_ALTA` (15), `SLA_MINUTOS_MEDIA`
  (240) y `SLA_MINUTOS_BAJA` (1440). Se reutiliza el ticket abierto de la conversación si existe.
- **Estado del SLA** (`sla_state`): `vence_en_segundos`, `infringido = (sla_due_at - ahora) < 0`
  (por el valor exacto, no truncado) mientras el ticket no esté `resuelto`, y
  `primera_respuesta_at` / `cumplido`.
- **Primera respuesta**: `mark_first_response` fija `first_response_at` una sola vez al asignar
  (`POST /api/tickets/{id}/assign`) o al responder (`POST /api/tickets/{id}/reply`).
- **Cola priorizada** (`queue`): ordena por (1) SLA incumplido, (2) prioridad `alta < media <
  baja`, (3) `sla_due_at` más próximo, (4) id.
- **Avisos internos** (`notify`): al escalar se crea una `Notification` con `target_role =
  "supervisor"`, `kind = "escalado"` y título `Caso <prioridad> · <contacto>`; además se publica
  un evento `notificacion` en el canal staff del bus (`/ws/staff`). La UI muestra la campanita
  con contador y panel de avisos. No se envían correos de notificación al equipo.

## Entrega por canal

- Web: respuesta por WebSocket (`ConnectionManager`), el cliente se suscribe con `ws_ticket`.
- WhatsApp:
  - `WHATSAPP_PROVIDER=baileys`: la respuesta se envía al puente local con
    `POST {WHATSAPP_BRIDGE_URL}/send` y cuerpo `{"to": "<dígitos>", "text": "..."}` (cabecera de
    puente si `WHATSAPP_BRIDGE_TOKEN` está definida). Entrante: el puente reenvía al webhook
    `POST /api/channels/whatsapp/webhook` un payload normalizado `{external_id, text, contact}`.
  - `WHATSAPP_PROVIDER=meta`: Graph API con `WHATSAPP_TOKEN` + `WHATSAPP_PHONE_ID`; la
    verificación del webhook responde el `hub.challenge` con `WHATSAPP_VERIFY_TOKEN`.
  - Sin credenciales ni puente: queda registrado como omitido.
- Correo (Gmail): la respuesta usa Gmail API. Si hay `GMAIL_CLIENT_ID`, `GMAIL_CLIENT_SECRET` y
  `GMAIL_REFRESH_TOKEN`, `gmail_access_token()` renueva el access token (caché hasta ~55 min y
  fallback a `GMAIL_TOKEN` si falla); si no hay trío OAuth, usa `GMAIL_TOKEN`. Mantiene el hilo
  con `In-Reply-To`, `References` y `threadId`; los asuntos con no-ASCII se codifican y decodifican
  con RFC 2047.
- Otros canales: sin envío, queda registrado.

Filtros de entrada de Gmail (evitan bucles y ruido): se ignoran los mensajes con etiqueta
`SENT`, los enviados desde la propia dirección del buzón (también `+alias`), los correos
automáticos/listas/rebotes (`Auto-Submitted`, `Precedence: bulk|list`, `List-Id`,
`List-Unsubscribe`, `multipart/report`, remitentes `mailer-daemon`, `postmaster`, `no-reply`,
`notifications` o asuntos DSN). La carpeta Spam se procesa **solo** si
`GMAIL_WATCH_LABELS` incluye `SPAM` (por defecto `INBOX`; en la demo `INBOX,SPAM`); los mensajes
con etiqueta `SPAM` se descartan si el watch no la incluye.

En modo cola (`QUEUE_BACKEND=redis`), `POST /api/chat` y los webhooks devuelven
`{"queued": True, "conversation_id": ...}` y la respuesta llega por WebSocket o por el canal
externo cuando el worker termina.

## Otros

- El chat web público no requiere autenticación; el resto de endpoints requiere token de usuario.
- Creación de usuarios solo `admin`.
- Tickets, respuestas y cola priorizada (`/api/tickets/queue`) solo roles `agente` y `supervisor`.
- Avisos: cada usuario autenticado ve los avisos de su rol o dirigidos a su `user_id`; marcar
  como leído un aviso ajeno devuelve 403.
- Conocimiento: lectura cualquier usuario autenticado; creación y reindexación solo `admin`.
- `external_id` único evita duplicados entre procesos.
- Ninguna herramienta escribe fuera de las tablas del CRM.
- Un pedido solo se consulta si pertenece al contacto de la conversación.
- Los textos muy largos que se envían a Clef se recortan a 2000 caracteres
  (`jev_client.MAX_STATE_TEXT`) para no superar el límite del servidor.
