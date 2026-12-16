# Modelo de datos

Corresponde a `app/db.py`. Tipos: en PostgreSQL `knowledge_docs.embedding` es `vector(N)`
(pgvector) y en otros motores JSON (`VectorType`). El resto de columnas JSON se guardan como
JSON en todos los motores.

## Tablas

### channel_state
Estado por canal (por ejemplo el último `historyId` procesado de Gmail).

| Columna | Tipo | Restricciones |
|---|---|---|
| id | Integer | PK |
| channel | String(40) | index |
| key | String(60) | |
| value | Text | default "" |
| updated_at | DateTime | default now() |
| | | UniqueConstraint(channel, key) |

### users
Autenticación y roles.

| Columna | Tipo | Restricciones |
|---|---|---|
| id | Integer | PK |
| email | String(255) | unique, index |
| name | String(120) | |
| role | String(30) | default "agente" (admin/agente/supervisor) |
| password_hash | String(255) | |
| active | Boolean | default True |

### contacts
Directorio centralizado.

| Columna | Tipo | Restricciones |
|---|---|---|
| id | Integer | PK |
| name | String(160) | |
| company | String(160) | default "" |
| email | String(255) | default "" |
| phone | String(60) | default "" |
| whatsapp | String(60) | default "" |
| channels | JSON | default [] |
| tags | JSON | default [] |
| notes | Text | default "" |
| identity_confidence | Float | nullable (última decisión de identidad) |
| identity_details | JSON | default [] (últimas 10 decisiones: modo, confianza, motivos, canal) |
| created_at | DateTime | default now() |

### conversations
Estado de la conversación.

| Columna | Tipo | Restricciones |
|---|---|---|
| id | Integer | PK |
| contact_id | Integer | FK contacts.id, index |
| channel | String(40) | default "web" |
| status | String(20) | default "abierta" (abierta/escalada/cerrada) |
| assigned_to | Integer | FK users.id, nullable |
| satisfaction | Integer | nullable (1-5) |
| created_at | DateTime | default now() |
| updated_at | DateTime | default now() |

Relación: `contact` (joined).

### messages
Historial unificado y clasificación.

| Columna | Tipo | Restricciones |
|---|---|---|
| id | Integer | PK |
| conversation_id | Integer | FK conversations.id, index |
| external_id | String(255) | unique, nullable (idempotencia) |
| direction | String(20) | entrante/saliente |
| sender | String(20) | cliente/ia/humano |
| channel | String(40) | default "web" |
| text | Text | |
| intent | String(60) | nullable |
| category | String(60) | nullable |
| priority | String(20) | nullable |
| confidence | Float | nullable |
| provider_message_id | String(255) | nullable |
| thread_id | String(255) | nullable |
| subject | String(255) | nullable |
| created_at | DateTime | default now(), index |

### tickets
Casos escalados.

| Columna | Tipo | Restricciones |
|---|---|---|
| id | Integer | PK |
| conversation_id | Integer | FK conversations.id, index |
| reason | Text | |
| status | String(20) | default "pendiente" (pendiente/en_atencion/resuelto) |
| priority | String(20) | default "media" (alta/media/baja) |
| assignee_id | Integer | FK users.id, nullable |
| sla_due_at | DateTime | nullable (vencimiento del SLA al abrir el ticket) |
| first_response_at | DateTime | nullable (primera respuesta humana) |
| created_at | DateTime | default now() |
| resolved_at | DateTime | nullable |

Relación: `conversation` (joined).

### notifications
Avisos del equipo humano dentro del CRM (escalados, SLA, asignaciones).

| Columna | Tipo | Restricciones |
|---|---|---|
| id | Integer | PK |
| target_role | String(30) | default "supervisor" |
| user_id | Integer | FK users.id, nullable |
| conversation_id | Integer | FK conversations.id, index |
| ticket_id | Integer | FK tickets.id |
| kind | String(40) | default "escalado" |
| title | String(200) | |
| body | Text | default "" |
| read_at | DateTime | nullable |
| created_at | DateTime | default now(), index |

### action_logs
Auditoría.

| Columna | Tipo | Restricciones |
|---|---|---|
| id | Integer | PK |
| conversation_id | Integer | FK conversations.id, index |
| message_id | Integer | FK messages.id, nullable |
| agent | String(60) | |
| action | String(80) | |
| payload | JSON | default {} |
| result | JSON | default {} |
| created_at | DateTime | default now() |

### knowledge_docs
Documentos con vector.

| Columna | Tipo | Restricciones |
|---|---|---|
| id | Integer | PK |
| title | String(200) | |
| content | Text | |
| category | String(60) | default "general" |
| source | String(200) | default "manual" |
| embedding | VectorType(vector_dim) | nullable |
| created_at | DateTime | default now() |

### orders
Pedidos que los agentes consultan.

| Columna | Tipo | Restricciones |
|---|---|---|
| id | Integer | PK |
| contact_id | Integer | FK contacts.id |
| code | String(40) | unique, index |
| product | String(200) | |
| status | String(60) | |
| total | Float | default 0 |

### opportunities
Oportunidades creadas por ventas.

| Columna | Tipo | Restricciones |
|---|---|---|
| id | Integer | PK |
| contact_id | Integer | FK contacts.id |
| note | Text | |
| status | String(40) | default "nueva" |
| external_id | String(80) | nullable (pipeline comercial externo simulado, `OPP-…`) |
| created_at | DateTime | default now() |

### solicitudes
Solicitudes creadas por agentes.

| Columna | Tipo | Restricciones |
|---|---|---|
| id | Integer | PK |
| contact_id | Integer | FK contacts.id, index |
| conversation_id | Integer | FK conversations.id, nullable |
| tipo | String(60) | |
| descripcion | Text | |
| estado | String(40) | default "recibida" |
| created_at | DateTime | default now() |

## Relaciones

- `contacts 1..* conversations`
- `conversations 1..* messages`
- `conversations 1..1 ticket` (cuando se escala)
- `conversations 1..* action_logs`
- `conversations 1..* notifications`, `tickets 1..* notifications` (nullable)
- `contacts 1..* orders`, `opportunities`, `solicitudes`
- `users 1..* tickets` (assignee), `conversations` (assigned_to), `notifications` (user_id)
- `messages 0..1 action_logs` (message_id)

## Correspondencia

Todas las tablas se crean con `Base.metadata.create_all` en `init_db()` y los cambios
incrementales se aplican en `app/migrations.py`: columnas de correo (`provider_message_id`,
`thread_id`, `subject`), `contacts.identity_confidence`/`identity_details`,
`tickets.priority`/`sla_due_at`/`first_response_at` (con backfill de prioridad y SLA para
tickets existentes), `opportunities.external_id`, tabla `notifications`, y el cambio de
dimensión de `knowledge_docs.embedding` (con recreación del índice ivfflat).
`uses_pgvector()` indica si el motor activo es PostgreSQL con pgvector.
