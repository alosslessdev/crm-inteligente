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

## Enrutado por agente sugerido

`orchestrator.process_inbound` usa `classification.agente_sugerido` si está en
`{ejecutor, soporte, ventas}`; en caso contrario usa `soporte`. El agente elegido determina
las herramientas disponibles (ver `app/agents.py`):

- `ejecutor`: consultar_pedido, actualizar_contacto, crear_solicitud, consultar_solicitud.
- `soporte`: crear_solicitud, consultar_base_conocimiento.
- `ventas`: consultar_base_conocimiento, registrar_oportunidad.

Si el agente solicita escalado (`result.escalate`), se abre un ticket y la conversación pasa a
`escalada`.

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

## Entrega por canal

- Web: respuesta por WebSocket (`ConnectionManager`), el cliente se suscribe con `ws_ticket`.
- WhatsApp: Graph API si hay `WHATSAPP_TOKEN` + `WHATSAPP_PHONE_ID`; sin credenciales se registra
  como omitido.
- Correo: Gmail API si hay `GMAIL_TOKEN`; mantiene el hilo con `In-Reply-To`, `References` y
  `threadId`.
- Otros canales: sin envío, queda registrado.

En modo cola (`QUEUE_BACKEND=redis`), `POST /api/chat` y los webhooks devuelven
`{"queued": True, "conversation_id": ...}` y la respuesta llega por WebSocket o por el canal
externo cuando el worker termina.

## Otros

- El chat web público no requiere autenticación; el resto de endpoints requiere token de usuario.
- Creación de usuarios solo `admin`.
- Tickets y respuestas solo roles `agente` y `supervisor`.
- Conocimiento: lectura cualquier usuario autenticado; creación y reindexación solo `admin`.
- `external_id` único evita duplicados entre procesos.
- Ninguna herramienta escribe fuera de las tablas del CRM.
- Un pedido solo se consulta si pertenece al contacto de la conversación.
