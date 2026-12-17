# API REST y WebSocket

Base URL: `http://127.0.0.1:8000`. Documentación interactiva en `/docs`. Autenticación: token
HMAC firmado en cabecera `Authorization: Bearer <token>` (excepto endpoints públicos indicados).

## Autenticación y usuario

### POST /api/auth/login
- Auth: ninguna.
- Body: `{"email": str, "password": str}`.
- Respuesta 200: `{"token": str, "user": {"id", "email", "name", "role"}}`.
- Errores: 401 credenciales incorrectas.

### GET /api/me
- Auth: usuario.
- Respuesta 200: `{"id", "email", "name", "role"}`.

### POST /api/users
- Auth: rol `admin`. Query: `role` (default `agente`).
- Body: `{"email": str, "password": str}`.
- Respuesta 201: usuario creado.
- Errores: 409 correo ya registrado.

## Salud y cola

### GET /api/health
- Auth: ninguna.
- Respuesta 200: `{"status": "ok", "jev": {...}, "canales": [...], "whatsapp": {"proveedor": "meta|baileys", "bridge": str|null}, "cola": {...}, "vectores": {"pgvector", "dimension", "embeddings"}}`.

### GET /api/queue/status
- Auth: usuario.
- Respuesta 200: estadísticas de la cola (`queue.stats()`).

## Chat y canales

### POST /api/chat
- Auth: ninguna (chat web público).
- Body: `ChatIn`: `{"text": str, "name"?: str, "email"?: str, "contact_id"?: int, "channel"?: str (default web), "conversation_id"?: int}`. Si `contact_id` viene informado se usa ese contacto existente (y se añade el canal); si no, se resuelve por `name`/`email`/detalles.
- Respuesta 200 (sync): resultado de `process_inbound` + `ws_ticket`.
- Respuesta 200 (cola): `{"queued": True, "conversation_id": int, "ws_ticket": str}`.
- Errores: 400 mensaje vacío; 404 conversación o contacto no encontrado.

### GET /api/channels/{channel}/webhook
- Auth: ninguna (verificación del proveedor).
- Query: parámetros del proveedor (p. ej. `hub.challenge`).
- Respuesta 200: texto del challenge.
- Errores: 403 verificación rechazada.

### POST /api/channels/{channel}/webhook
- Auth: `X-Webhook-Token` si `CHANNEL_WEBHOOK_TOKEN` está configurado.
- Body: payload del proveedor (objeto JSON). Formatos aceptados:
  - `whatsapp` con `WHATSAPP_PROVIDER=baileys`: payload normalizado del puente
    `{"external_id", "text", "contact": {"name", "whatsapp", "channel"}}`; con Meta Cloud API,
    el payload de mensajes/estados.
  - `email` / `gmail`: sobre Pub/Sub `{"message": {"data": "<base64url>", ...}}` (Push) o el mismo
    sobre reenviado por `scripts/gmail_pull_bridge.py` (Pull); también payload normalizado.
  - canal genérico: `{"external_id", "text", "contact"}`.
- Respuesta 200: `{"proveedor": str, "total": int, "resultados": [...]}` (sync o encolado según cola).
- Errores: 401 token de canal inválido.

### POST /api/conversations/{conversation_id}/rating
- Auth: ninguna (invitado del chat).
- Body: `{"satisfaction": int (1-5)}`.
- Respuesta 200: `{"ok": True, "satisfaction": int}`.
- Errores: 404 conversación no encontrada.

## Contactos y conversaciones

### GET /api/contacts
- Auth: usuario. Query: `q` (filtro por nombre/empresa/correo).
- Respuesta 200: lista de contactos con contadores de conversaciones.

### POST /api/contacts
- Auth: usuario.
- Body: `ContactIn`: `{"name": str, "company"?: str, "email"?: str, "phone"?: str, "whatsapp"?: str, "channels"?: list, "tags"?: list, "notes"?: str}`.
- Respuesta 201: `{"id": int, ...campos}`.

### GET /api/contacts/{contact_id}
- Auth: usuario.
- Respuesta 200: contacto con conversaciones (y mensajes), pedidos y solicitudes.
- Errores: 404 contacto no encontrado.

### GET /api/conversations
- Auth: usuario.
- Respuesta 200: lista de conversaciones ordenadas por `updated_at` desc.

### GET /api/conversations/{conversation_id}
- Auth: usuario o ticket de invitado (`?ticket=...`).
- Respuesta 200: conversación con mensajes.
- Errores: 401 no autorizado; 404 conversación no encontrada.

## Intervención humana

### GET /api/tickets
- Auth: roles `agente` o `supervisor`. Query: `status` opcional.
- Respuesta 200: lista de tickets con contacto, canal, motivo, estado, responsable, prioridad y mensajes.

### POST /api/tickets/{ticket_id}/assign
- Auth: roles `agente` o `supervisor`.
- Respuesta 200: `{"ok": True, "assignee": {...}}`.
- Errores: 404 ticket no encontrado.

### POST /api/tickets/{ticket_id}/reply
- Auth: roles `agente` o `supervisor`.
- Body: `{"text": str}`.
- Respuesta 200: `{"ok": True, "message_id": int, "delivery": {...}}`.
- Errores: 404 ticket no encontrado; 409 ticket ya resuelto.

### POST /api/tickets/{ticket_id}/resolve
- Auth: roles `agente` o `supervisor`.
- Body: `{"satisfaction"?: int (1-5)}`.
- Respuesta 200: `{"ok": True, "status": "resuelto", "delivery": {...}}`.
- Errores: 404 ticket no encontrado.

### GET /api/tickets/queue
- Auth: roles `agente` o `supervisor`.
- Respuesta 200: lista de tickets abiertos ordenada por urgencia (primero SLA incumplido, luego
  prioridad `alta < media < baja`, luego `sla_due_at` más próximo): `[{"id", "conversation_id",
  "contact_name", "channel", "reason", "status", "assignee_id", "created_at", "sla": {"prioridad",
  "sla_due_at", "vence_en_segundos", "infringido", "primera_respuesta_at", "cumplido"}}]`.
- Notas: asignar (`/assign`) o responder (`/reply`) fija `first_response_at` la primera vez.

## Avisos del equipo humano

### GET /api/notifications
- Auth: usuario. Query: `unread` (bool, opcional; si es `true` solo no leídos).
- Respuesta 200: avisos del rol del usuario o dirigidos a su `user_id`, orden `id` desc, límite
  50: `[{"id", "kind", "title", "body", "ticket_id", "conversation_id", "leida", "created_at"}]`.

### POST /api/notifications/{notification_id}/read
- Auth: usuario dueño del aviso (rol coincide o `user_id`).
- Respuesta 200: `{"ok": True, "id": int}`.
- Errores: 404 aviso no encontrado; 403 el aviso no es del usuario.

### POST /api/notifications/read-all
- Auth: usuario.
- Respuesta 200: `{"ok": True, "actualizadas": int}`.

## Analítica, conocimiento y auditoría

### GET /api/analytics/summary
- Auth: usuario.
- Respuesta 200: KPIs y series para los gráficos.

### GET /api/knowledge
- Auth: usuario.
- Respuesta 200: lista de documentos (contenido truncado a 160 caracteres).

### POST /api/knowledge
- Auth: rol `admin`.
- Body: `KnowledgeIn`: `{"title": str, "content": str, "category"?: str, "source"?: str}`.
- Respuesta 201: `{"id": int, "title": str, "category": str}`.

### POST /api/knowledge/reindex
- Auth: rol `admin`.
- Respuesta 200: `{"ok": True, "embeddings": str, "dimension": int}`.

### GET /api/admin/jev-prompt
- Auth: rol `admin` (sin token 401; roles `agente`/`supervisor` 403).
- Respuesta 200: `{"engine": str, "model": str, "system_prompt": str, "user_prompt_template": str, "example_user_prompt": str, "notes": [str]}`. Expone la fuente de verdad del prompt activo de JEV en `app/jev.py` (motor y modelo según `JEV_ENGINE`; plantilla del prompt de usuario con los últimos 4 mensajes de historial recortados a 200 caracteres; ejemplo renderizado). Las notas indican que el respaldo heurístico no usa prompt y que el motor `clef` usa las preguntas de decisión de `app/jev_client.py`.

### GET /api/audit
- Auth: usuario. Query: `limit` (default 50, máximo 300).
- Respuesta 200: lista de entradas de auditoría.

## Tiempo real

### WS /ws?ticket=...
- Auth: ticket de invitado (`ws_ticket`).
- Mensajes entrantes: JSON `{"text": str}` o texto plano.
- Mensajes salientes: eventos `mensaje`, `escalado`, `resuelto` publicados por el bus.
- Códigos de cierre: 4401 token inválido, 4404 conversación inexistente.

### WS /ws/staff?token=...
- Auth: token de usuario (Bearer equivalente en query `token`).
- Mensajes salientes: eventos `{"type": "notificacion", "id", "titulo", "prioridad", "ticket_id",
  "conversation_id"}` publicados en el canal staff del bus cuando se escala un caso.
- Códigos de cierre: 4401 token inválido.
