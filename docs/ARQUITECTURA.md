# Arquitectura del CRM inteligente

Diagrama de alto nivel en Mermaid: [`ARQUITECTURA.mmd`](ARQUITECTURA.mmd) (se abre en
[mermaid.live](https://mermaid.live) o directamente en GitHub).

## Relación con el diagrama original

| Capa del diagrama | Implementación en este proyecto |
|---|---|
| Capa de presentación | `web/` (SPA sin build: dashboard, contactos, bandeja con cola SLA y avisos, chat, conocimiento, auditoría) |
| Capa de comunicación | `app/main.py` (API Gateway REST + auth/roles), `/ws` (chat), `/ws/staff` (avisos), `app/channels.py` (adaptadores), `whatsapp-bridge/` (Baileys) |
| Capa de inteligencia artificial | `jev.py`/`jev_client.py` (clasificador JEV), `orchestrator.py` (orquestador), `agents.py` (10 herramientas; 4 externas simuladas), `identity.py` (identidad), `rag.py` + `embeddings.py` (conocimiento), `llm_provider.py` (inferencia) |
| Intervención humana | `tickets.py` (prioridad, SLA, cola, avisos) + `GET/POST /api/tickets/...` + `/api/notifications` + bandeja en la UI; respuesta al cliente por su canal y CSAT |
| Capa de datos | `db.py` (PostgreSQL con pgvector o SQLite), `ActionLog` (auditoría), `KnowledgeDoc` (vectores), `Notification`, `ChannelState`, `queue.py` y `events.py` (Redis) |

### Correcciones aplicadas al diagrama

1. Los dashboards **no leen la base directamente**: consumen `/api/analytics/summary`.
2. La intervención humana **cierra el ciclo**: humano → API → canal (WebSocket en web) → cliente,
   y el ticket pasa a `resuelto` con CSAT.
3. El estado de conversación es explícito (`Conversation.status`, `assigned_to`, historial en
   `Message`) y no depende de la memoria del proceso.
4. Las reglas de escalado están en `jev.escalation_policy`, no implicadas: confianza baja,
   intenciones `queja`, `cancelacion`, `dato_sensible`, `solicita_humano`, agente sugerido
   `humano` o `requiere_autorizacion`.
5. Cada decisión, herramienta y envío se registra en `ActionLog` con payload y resultado; la
   decisión de identidad se audita en `contacts.identity_details`.
6. **Autenticación y roles** (`admin`, `agente`, `supervisor`) en el gateway, con token HMAC.
7. **Worker explícito** (`crm-worker`) como consumidor de la cola Redis y **bus de eventos**
   (pub/sub) que difunde las respuestas a los WebSocket.
8. **Canales reales**: chat web, Gmail (OAuth + `users.watch` `INBOX,SPAM` + Cloud Pub/Sub Push
   o Pull), WhatsApp (Baileys con puente local QR o Meta Cloud API) y webhook genérico. El
   adaptador de Gmail filtra `SENT`, el propio buzón/+alias y automáticos/rebotes/listas.
9. **Identidad del cliente entre canales** (`app/identity.py`) y **sistemas externos simulados**
   (ERP, envíos, pagos, CRM externo) declarados como tales.
10. **Cola humana con SLA y avisos internos**: prioridad, vencimiento, primera respuesta, cola
    priorizada y `notifications` + `/ws/staff` (sin correos de aviso al equipo).
11. pgvector es una extensión de **PostgreSQL** (no un almacén vectorial separado) y la
    **evaluación** del clasificador (`app/evaluation.py` + `data/evaluation/jev_dataset.jsonl`)
    forma parte del sistema.

## JEV (clasificador)

JEV clasifica cada mensaje con un modelo. Hay cuatro motores, elegibles con `JEV_ENGINE`:

| Motor | Qué usa | Cuándo |
|---|---|---|
| `clef` | API **Jev/SystemOne** (`POST /v1/systemone`): modelos de decisión de Cloudflare (Clef, Clef-Flash) que devuelven probabilidades por opción, sin generar texto | Opcional: inferencia local/offline y evaluación calibrada del umbral `noul` (consume GPU/batería) |
| `opencode` | CLI headless de opencode con el modelo configurado | **Motor por defecto** (`opencode/deepseek-v4.1-flash-free`), sin GPU local |
| `openai` | Cualquier API compatible con OpenAI (Ollama, vLLM…) | Inferencia local con modelos generativos |
| `heuristico` | Reglas por palabras clave | Pruebas deterministas; nunca se presenta como JEV |

`JEV_ENGINE` rige únicamente al clasificador JEV: `llm_provider.complete/complete_json` aceptan un
`engine` explícito y `jev.classify` pasa `settings.jev_engine`, de modo que `JEV_ENGINE=opencode`
coexiste con `AGENT_ENGINE=openai` (Ollama) sin que JEV use el motor de los agentes.

Con el motor `clef`, `app/jev_client.py` traduce la taxonomía del CRM a preguntas tipadas
(`choice` para intención, categoría, tipo de solicitud y agente; `score` para la prioridad;
`noul` para "¿hace falta una persona?") y lee la respuesta: opción elegida, confianza y
probabilidades. La confianza de la clasificación es la de la respuesta de `intent` y el escalado
combina la probabilidad de `escalar` con la política de `jev.escalation_policy`. Las entidades
(código de pedido, correo, teléfono) las extrae el CRM del texto, porque un modelo de decisiones
clasifica pero no extrae.

| Campo | Contenido |
|---|---|
| `intent` | consulta_pedido, soporte_tecnico, cotizacion, cancelacion, queja, actualizar_contacto, saludo, dato_sensible, solicita_humano, consulta_general |
| `category` | postventa, soporte, ventas, general |
| `priority` | alta, media, baja |
| `tipo_solicitud` | consulta, accion, reclamo, venta, soporte, seguimiento, saludo |
| `confidence` | 0–1 |
| `agente_sugerido` | soporte, ventas, ejecutor, humano |
| `requiere_autorizacion` | booleano |
| `entidades` | codigo_pedido, email, telefono, empresa, producto |
| `source` | `clef`, `opencode`, `openai` o `fallback_heuristico` |

Si el motor falla, la clasificación cae al respaldo determinístico y queda marcada como
`fallback_heuristico`: nunca se presenta como JEV.

### Motor local: Cloudflare Clef (opcional)

Clef (27B) y Clef-Flash (9B) son modelos de decisión: reciben el estado y un esquema de
preguntas tipadas y devuelven probabilidades, sin generar texto. Se sirven en local con
`llama.cpp` (GGUF oficial `ggml-org/Clef-Flash-GGUF`) y exponen la API Jev/SystemOne en
`POST /v1/systemone`; `scripts/run_clef_local.sh` deja el servidor en marcha y
`docs/CLEF_LOCAL.md` recoge los requisitos de hardware.

Medido en un RTX 3060 de 6 GB con el esquema completo del CRM (6 preguntas, 1101 tokens):
**1,0–2,1 s por decisión con GPU (28 capas)** frente a 34–43 s en CPU. El cliente reintenta
ante 503 (el servidor responde «Loading model» mientras carga) y, si se agota `CLEF_TIMEOUT`,
cae al respaldo heurístico marcado como tal.

El escalado se decide con dos umbrales distintos: `ESCALATION_CONFIDENCE` (confianza de la
intención) y `CLEF_ESCALATION_PROBABILITY` (probabilidad de la respuesta `noul` «¿hace falta una
persona?»). El barrido sobre las 40 muestras etiquetadas sitúa el segundo en una meseta entre
0.65 y 0.95 (precisión 0.80, recall 1.00, accuracy 0.85), por eso 0.7 es el valor por defecto.

Los agentes ejecutores sí necesitan un modelo generativo, así que los motores se separan:
`JEV_ENGINE` elige el clasificador (`opencode` por defecto o `clef` si se requiere local) y
`AGENT_ENGINE` el de los agentes (por ejemplo `openai` con Ollama local). El servicio
`clef-server` puede quedar detenido mientras JEV use `opencode`.


## Agentes ejecutores con herramientas

Cada agente expone un subconjunto de herramientas; el modelo elige una y el agente la ejecuta:

| Herramienta | Agentes | Efecto |
|---|---|---|
| `consultar_pedido` | ejecutor | Estado de un pedido **del propio cliente** |
| `actualizar_contacto` | ejecutor | Actualiza email, teléfono, WhatsApp o empresa |
| `crear_solicitud` | ejecutor, soporte | Registra una `Solicitud` con folio |
| `consultar_solicitud` | ejecutor | Lista las solicitudes del cliente |
| `consultar_base_conocimiento` | soporte, ventas | Recuperación RAG con fuente |
| `registrar_oportunidad` | ventas | Crea una `Opportunity` para seguimiento |
| `consultar_erp` | ejecutor | **Simulado**: inventario y precio en el ERP |
| `consultar_envio` | ejecutor | **Simulado**: seguimiento en la transportadora |
| `generar_pago` | ejecutor | **Simulado**: enlace de pago de la pasarela |
| `sincronizar_crm_externo` | ventas | **Simulado**: alta en el pipeline comercial externo |

Invariantes de seguridad: un pedido solo se consulta si pertenece al contacto de la
conversación; la actualización de contacto solo acepta campos permitidos y valida el correo;
ninguna herramienta escribe fuera de las tablas del CRM.

### Sistemas externos simulados

El proyecto no se integra con ERP, transportadoras, pasarelas de pago ni un CRM externo: son
sistemas de terceros fuera del alcance. Para poder demostrar el flujo completo sin
credenciales ajenas, esas cuatro herramientas responden con **datos simulados y
deterministas** (mismo argumento → misma respuesta) y cada respuesta declara su origen
(`erp-simulado`, `transportadora-simulada`, `pasarela-simulada`, `externo-simulado`) para que
nunca se confunda un dato simulado con uno real. El pipeline comercial externo guarda el
identificador recibido en `opportunities.external_id`.

## Modelo de datos

| Tabla | Responsabilidad |
|---|---|
| `users` | Autenticación y roles (`admin`, `agente`, `supervisor`) |
| `contacts` | Directorio centralizado: correo, teléfono, WhatsApp, canales, etiquetas |
| `conversations` | Estado de la conversación, canal, asignación y satisfacción |
| `messages` | Historial unificado, clasificación de cada mensaje y `external_id` único |
| `tickets` | Casos escalados, responsable, estado, **prioridad**, **vencimiento del SLA** y primera respuesta |
| `notifications` | Avisos del equipo humano dentro del CRM (escalados, SLA) |
| `solicitudes` | Solicitudes creadas por los agentes (tipo, descripción, estado) |
| `action_logs` | Auditoría de JEV, agentes, herramientas, humanos y envíos |
| `knowledge_docs` | Documentos con vector (pgvector; embeddings reales 768 dims o respaldo hash 256) |
| `orders`, `opportunities` | Datos que los agentes consultan o crean |

## Identidad del cliente entre canales

El mismo cliente escribe por el chat web, por WhatsApp o por correo. `app/identity.py`
decide si un mensaje pertenece a una ficha ya conocida:

1. **Identificador exacto** (correo, WhatsApp o teléfono): es el mismo contacto.
2. **Teléfono con otro formato** (con o sin prefijo internacional): mismo contacto.
3. **Detalles del cliente**: si el nombre normalizado coincide y hay **una sola** ficha con
   ese nombre, y ningún dato entra en conflicto (correo distinto, otro WhatsApp), se reutiliza
   esa ficha y se completan los canales que falten. La decisión queda registrada en
   `contacts.identity_confidence` e `contacts.identity_details`.
4. **Nombres ambiguos** (varias fichas con el mismo nombre) o **datos en conflicto**: se crea
   una ficha nueva. Es preferible duplicar antes que mezclar dos clientes distintos.

## Escalado a humano: prioridad, SLA y avisos

`app/tickets.py` define la cola de trabajo del equipo humano:

- **Prioridad**: la del clasificador de JEV (`queja`, `dato_sensible` y `solicita_humano` son
  `alta`; `cancelacion`, `cotizacion`, `soporte_tecnico` y `consulta_pedido` son `media`; el
  resto `baja`).
- **SLA**: al abrir el ticket se fija `sla_due_at` según la prioridad (15 min, 4 h y 24 h por
  defecto, configurables con `SLA_MINUTOS_ALTA`, `SLA_MINUTOS_MEDIA`, `SLA_MINUTOS_BAJA`).
  `first_response_at` registra la primera respuesta humana.
- **Cola priorizada** (`GET /api/tickets/queue`): primero lo que ya incumplió el SLA, luego por
  prioridad y, a igualdad, por vencimiento más próximo.
- **Avisos dentro del CRM** (`notifications`): cada escalado deja un aviso para el rol
  `supervisor`, que la UI muestra en la campanita de la cabecera y que llega en tiempo real por
  el WebSocket `/ws/staff`.

## Canales

`app/channels.py` define adaptadores con cuatro responsabilidades: verificar el webhook
(`hub.challenge` de WhatsApp), normalizar el payload del proveedor a `InboundMessage`, construir
la petición de salida (`build_request`, verificable sin red) y enviar la respuesta cuando hay
credenciales. Un payload normalizado (`external_id`, `text`, `contact`) funciona en cualquier
canal, de modo que añadir un canal nuevo es registrar un adaptador en `ADAPTERS`.

El correo mantiene el hilo: el `Message-ID` y el `threadId` entrantes se guardan en
`messages.provider_message_id` y `messages.thread_id`, y la respuesta se envía con
`In-Reply-To`, `References` y `threadId`. El estado por canal (el último `historyId` de Gmail)
persiste en la tabla `channel_state`, de modo que un reinicio no pierde el punto de partida y el
adaptador recurre a una sincronización de la bandeja reciente cuando el historial caducó.

## Pipeline de atención

1. **Ingesta** — `POST /api/chat` o `POST /api/channels/{canal}/webhook`. `external_id` evita
   duplicar mensajes reenviados por los proveedores.
2. **Clasificación** — JEV con el historial reciente y el canal como contexto.
3. **Decisión** — `orchestrator.process_inbound()` aplica la política de escalado y elige agente.
4. **Ejecución** — selección de herramienta, ejecución y redacción; cada paso se audita.
5. **Entrega** — mensaje persistido, enviado por el adaptador del canal y difundido por
   `ConnectionManager` a los WebSocket de la conversación.
6. **Intervención** — el humano toma el ticket, responde y lo resuelve asignando CSAT.

## Métricas del dashboard

| KPI | Definición |
|---|---|
| 1ª respuesta | Media de minutos entre el primer mensaje entrante y el primero saliente |
| Resueltos por IA | % de conversaciones no escaladas con al menos una respuesta del agente |
| Escalados | % de conversaciones con estado `escalada` |
| CSAT | Media de satisfacción (1–5) informada al cerrar casos |
| Series | mensajes diarios, canales, intenciones, acciones de agentes y estados de tickets |

## Evaluación

`tests/test_crm.py` cubre el pipeline con un modelo simulado y, con `JEV_INTEGRATION=1`, con
opencode real. Además `app/evaluation.py` + `data/evaluation/jev_dataset.jsonl` (40 mensajes
etiquetados) calculan precisión, recall y F1 por intención, matriz de confusión, métricas de
escalado y barrido de umbrales; `scripts/evaluate_jev.py` escribe los informes en `reports/`.

## Embeddings y base vectorial

`app/embeddings.py` resuelve el motor: `ollama` (por defecto si hay un servidor local), `openai`
(API compatible) o `hash` (respaldo determinista sin red). `bootstrap.align_embeddings()` sondea la
dimensión del modelo al arrancar y, si no coincide con la columna `vector(N)`, la recrea y
recalcula los embeddings; `scripts/reindex_embeddings.py` hace lo mismo de forma explícita.

Con embeddings reales la recuperación es semántica: "quiero devolver el producto y que me
devuelvan el dinero" encuentra *Política de devoluciones* (0.71), algo imposible con el respaldo
léxico basado en hashing.

## Migraciones de esquema

`create_all()` no altera tablas existentes, así que `app/migrations.py` aplica los cambios
incrementales: columnas `provider_message_id`, `thread_id` y `subject` en `messages`;
`contacts.identity_confidence` e `identity_details`; `tickets.priority`, `sla_due_at` y
`first_response_at` (con backfill de prioridad y SLA para tickets previos);
`opportunities.external_id`; tabla `notifications`; y el cambio de dimensión de
`knowledge_docs.embedding` (con recreación del índice ivfflat).

## Evaluación de JEV

`app/evaluation.py` + `data/evaluation/jev_dataset.jsonl` (40 mensajes etiquetados) miden la
calidad del clasificador: precisión, recall y F1 por intención, matriz de confusión, métricas de
escalado y barrido de umbrales. El CLI `scripts/evaluate_jev.py` escribe informes JSON y Markdown
en `reports/`.

## Base vectorial (pgvector)

`knowledge_docs.embedding` es `vector(N)` en PostgreSQL y JSON en SQLite (`VectorType` en
`db.py`); `N` es `VECTOR_DIM` (256 por defecto para el respaldo hash, 768 con `nomic-embed-text`,
alignado automáticamente al arrancar). `init_db()` crea la extensión y el índice:

```sql
CREATE EXTENSION IF NOT EXISTS vector;
CREATE INDEX IF NOT EXISTS knowledge_docs_embedding_idx
  ON knowledge_docs USING ivfflat (embedding vector_cosine_ops) WITH (lists = 100);
```

`rag.retrieve()` calcula el vector de la consulta con el motor de embeddings configurado y
ejecuta la búsqueda en el motor:

```sql
SELECT id, 1 - (embedding <=> CAST(:qv AS vector)) AS score
FROM knowledge_docs ORDER BY embedding <=> CAST(:qv AS vector) LIMIT :k
```

Con SQLite cae a coseno en Python. La interfaz `retrieve(db, query, k)` no cambia.

## Colas y eventos (Redis)

| Pieza | Responsabilidad |
|---|---|
| `queue.py` | Lista `crm:jobs` (LPUSH/BRPOP), `crm:jobs:failed` y estadísticas |
| `worker.py` | Consume trabajos, ejecuta el pipeline y reintenta hasta `WORKER_MAX_ATTEMPTS` |
| `events.py` | Publica en `crm:events:{conversation_id}`; cada API suscrita reenvía a sus WebSocket |

En modo cola la API crea contacto y conversación, encola `{"conversation_id","contact_id","text",
"channel","external_id"}` y responde `{"queued": true}`; el worker clasifica, ejecuta el agente,
persiste la respuesta y la publica. Si Redis no está disponible, `QUEUE_BACKEND=sync` procesa en
el proceso de API y el bus usa `ConnectionManager` en memoria.

Detalle de implementación: el cliente de cola usa `socket_timeout=None` porque redis-py aplica 5 s
por defecto y abortaría el `BRPOP`; el worker se reconecta y sale con código 1 tras cinco fallos
consecutivos.

## Paso a producción

- **Escalado horizontal**: ya hay pub/sub entre procesos; falta desplegar varios workers y APIs
  detrás de un balanceador y vigilar `crm:jobs:failed`.
- **Canales**: Gmail (OAuth + Pub/Sub Push o Pull) y WhatsApp (Baileys con QR o Meta Cloud API)
  ya funcionan con credenciales reales en la demo. En producción conviene un dominio HTTPS
  propio (no un túnel temporal), validar la firma `X-Hub-Signature-256` de Meta y OIDC en
  Pub/Sub, y programar la renovación del `users.watch` de Gmail.
- **Integraciones externas**: ERP, envíos, pagos y CRM externo están simulados; sustituirlos
  por APIs reales detrás de las mismas herramientas.
- **Datos y seguridad**: migraciones con Alembic, multi-tenant, rate limiting y paginación,
  `SECRET_KEY` real, rotación de tokens, consentimiento y retención de datos personales.
- **Evaluación**: ampliar el conjunto etiquetado (hoy 40 casos) y repetir el barrido de
  umbrales con tráfico real.
