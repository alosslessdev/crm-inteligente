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
- Respuesta 200: `{"status": "ok", "jev": {...}, "canales": [...], "cola": {...}, "vectores": {"pgvector", "dimension", "embeddings"}}`.

### GET /api/queue/status
- Auth: usuario.
- Respuesta 200: estadísticas de la cola (`queue.stats()`).

## Chat y canales

### POST /api/chat
- Auth: ninguna (chat web público).
- Body: `ChatIn`: `{"text": str, "name"?: str, "email"?: str, "channel"?: str (default web), "conversation_id"?: int}`.
- Respuesta 200 (sync): resultado de `process_inbound` + `ws_ticket`.
- Respuesta 200 (cola): `{"queued": True, "conversation_id": int, "ws_ticket": str}`.
- Errores: 400 mensaje vacío; 404 conversación no encontrada.

### GET /api/channels/{channel}/webhook
- Auth: ninguna (verificación del proveedor).
- Query: parámetros del proveedor (p. ej. `hub.challenge`).
- Respuesta 200: texto del challenge.
- Errores: 403 verificación rechazada.

### POST /api/channels/{channel}/webhook
- Auth: `X-Webhook-Token` si `CHANNEL_WEBHOOK_TOKEN` está configurado.
- Body: payload del proveedor (objeto JSON).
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

### GET /api/audit
- Auth: usuario. Query: `limit` (default 50, máximo 300).
- Respuesta 200: lista de entradas de auditoría.

## Tiempo real

### WS /ws?ticket=...
- Auth: ticket de invitado (`ws_ticket`).
- Mensajes entrantes: JSON `{"text": str}` o texto plano.
- Mensajes salientes: eventos `mensaje`, `escalado`, `resuelto` publicados por el bus.
- Códigos de cierre: 4401 token inválido, 4404 conversación inexistente.
