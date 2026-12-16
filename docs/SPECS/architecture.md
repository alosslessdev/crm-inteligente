# Arquitectura técnica

Resumen de la arquitectura del sistema. Detalle por módulo en [`docs/ARQUITECTURA.md`](../ARQUITECTURA.md)
y diagrama final en [`docs/ARQUITECTURA.mmd`](../ARQUITECTURA.mmd).

## Capas

| Capa | Implementación |
|---|---|
| Presentación | `web/` (SPA sin build: dashboard, contactos, bandeja con cola SLA y avisos, chat, conocimiento, auditoría) |
| Comunicación | `app/main.py` (API REST), `/ws` (chat) y `/ws/staff` (avisos al equipo), `app/channels.py` (adaptadores de canal), `whatsapp-bridge/` (puente Baileys) |
| Inteligencia | `app/jev.py` + `app/jev_client.py` (clasificador JEV), `app/orchestrator.py`, `app/agents.py` (10 herramientas, 4 externas simuladas), `app/rag.py`, `app/embeddings.py`, `app/llm_provider.py` |
| Identidad | `app/identity.py` (consolidación del cliente entre canales por identificadores y detalles) |
| Intervención humana | `app/tickets.py` (prioridad, SLA, cola, avisos), `GET/POST /api/tickets/...`, `/api/notifications`, bandeja en la UI |
| Datos | `app/db.py` (PostgreSQL+pgvector o SQLite), `ActionLog` (auditoría), `KnowledgeDoc` (vectores), `Notification`, `app/queue.py` y `app/events.py` (Redis) |

## Procesos

- `crm-server` (puerto 8000): gateway REST + WebSocket, dashboard y API del agente.
- `crm-worker` (sin puerto): consume la cola Redis y ejecuta JEV + agentes.
- `clef-server` (puerto 8081, **opcional**): Clef-Flash 9B local (Jev/SystemOne). Solo se usa con
  `JEV_ENGINE=clef`; por defecto JEV usa `opencode` y `clef-server` puede quedar detenido para no
  consumir GPU/batería.
- Ollama (puerto 11434): embeddings y modelo de los agentes.
- PostgreSQL + pgvector (puerto 5432): datos del CRM y vectores.
- Redis (puerto 6379): cola de trabajos y bus de eventos.
- `wa-bridge` (puerto 8091): sesión Baileys del **CRM** (envía las respuestas).
- `wa-bridge-user` (puerto 8092, opcional): sesión Baileys del **usuario simulado**; no reenvía
  al CRM (`BRIDGE_FORWARD=0`, `BRIDGE_IGNORE_FROM`).
- Gmail: suscripción Pub/Sub (`gmail-push-sub`) en modo Push al webhook del CRM o modo Pull con
  `scripts/gmail_pull_bridge.py`; `users.watch` renovado por timer diario.

## Puertos

| Proceso | Puerto | Función |
|---|---|---|
| crm-server | 8000 | Gateway REST + WebSocket |
| clef-server | 8081 | Clef-Flash 9B local (opcional; solo con `JEV_ENGINE=clef`) |
| wa-bridge | 8091 | Puente Baileys del CRM (QR) |
| wa-bridge-user | 8092 | Puente Baileys de usuario simulado (opcional) |
| Ollama | 11434 | Embeddings y modelo de agentes |
| PostgreSQL + pgvector | 5432 | Datos y vectores |
| Redis | 6379 | Cola y pub/sub |
| crm-worker | — | Sin puerto propio |

## Stack

- Backend: FastAPI, SQLAlchemy, PostgreSQL con pgvector o SQLite, Redis.
- Inferencia JEV: opencode (por defecto, `opencode/deepseek-v4.1-flash-free`), Clef (Jev/SystemOne,
  opcional/local), API compatible OpenAI, modo heurístico. `JEV_ENGINE` y `AGENT_ENGINE` son
  independientes.
- Embeddings: Ollama (`nomic-embed-text`), API compatible OpenAI o respaldo determinista con hashing.
- Puente WhatsApp: Node.js + `@whiskeysockets/baileys` (QR, sin app de Meta).
- Frontend: vanilla JS servido como archivos estáticos.
- Pruebas: pytest (`117 passed, 7 skipped`; los 7 omitidos son infraestructura/integración
  opt-in con `CRM_INFRA=1` o `JEV_INTEGRATION=1`) y CI GitHub Actions en Python 3.11/3.12.

## Diagrama final

`docs/ARQUITECTURA.mmd` incorpora, además de las capas del diagrama conceptual original:

- **Autenticación y roles** (`admin`, `agente`, `supervisor`) en el gateway.
- **Worker** como consumidor explícito de Redis y **bus de eventos** (pub/sub) hacia los
  WebSocket.
- **Canales concretos**: Gmail + Cloud Pub/Sub, WhatsApp (Baileys/Meta) y webhook genérico.
- **Resolución de identidad** entre canales antes de reutilizar/crear el contacto.
- **Cola humana** con prioridad, SLA y **notificaciones** (`notifications` + `/ws/staff`).
- **Ingesta de conocimiento** (documento → embedding → pgvector) y **evaluación** del clasificador.
- **Sistemas externos simulados** (ERP, envíos, pagos, CRM externo) tras las herramientas.
- pgvector dentro de PostgreSQL (sin un "Vector Store" separado) y dashboards que consultan
  la API, no la base directamente.

## Decisiones

- **Motor de JEV**: `opencode` es el motor activo por defecto (CLI headless con
  `opencode/deepseek-v4.1-flash-free`, sin usar GPU local); Clef/Clef-Flash quedan disponibles
  como motor de decisiones opcional para inferencia local/offline y para la evaluación calibrada
  del umbral `noul`. Los agentes ejecutores necesitan un modelo generativo, por eso los motores se
  separan: `llm_provider.complete/complete_json` aceptan un `engine` explícito y
  `jev.classify` pasa `settings.jev_engine`, de modo que `JEV_ENGINE=opencode` convive con
  `AGENT_ENGINE=openai` (Ollama) sin que JEV use el motor de los agentes.

- **pgvector**: permite búsqueda por similitud coseno dentro de PostgreSQL, reutilizando la misma
  base transaccional y manteniendo la interfaz `rag.retrieve(db, query, k)` idéntica al respaldo
  en SQLite (coseno en Python). `VectorType` abstrae el tipo (`vector(N)` en PostgreSQL, JSON
  en otros motores) y el arranque alinea la dimensión automáticamente.
- **Redis**: desacopla la ingesta de la ejecución (cola `crm:jobs` con reintentos) y difunde las
  respuestas entre procesos (pub/sub `crm:events:{conversation_id}`), lo que permite varios
  workers y APIs detrás de un balanceador. Sin Redis, el procesamiento ocurre en el proceso de API
  usando `ConnectionManager` en memoria.
- **SQLite por defecto**: el proyecto arranca sin servicios externos (`data/crm.db`), útil para
  pruebas y desarrollo.
- **Idempotencia por `external_id`**: la columna `messages.external_id` es única y el orquestador
  descarta duplicados antes de procesar.
- **Aislamiento de pedidos por contacto**: `consultar_pedido` solo devuelve el pedido si su
  `contact_id` coincide con el de la conversación.
- **Identidad conservadora**: identificador exacto o teléfono equivalente une siempre; el nombre
  solo une si hay una única ficha con ese nombre normalizado y sin datos en conflicto; nombres
  ambiguos o datos en conflicto crean ficha nueva. La decisión queda en `identity_details`.
- **SLA y prioridad en la cola humana**: prioridad derivada de la intención de JEV y SLA
  configurable por prioridad (`SLA_MINUTOS_ALTA/MEDIA/BAJA`); la cola coloca primero lo que ya
  incumplió el SLA.
- **Baileys para WhatsApp**: permite una demo real sin app de Meta ni plantillas aprobadas. La
  sesión se marca disponible y sincroniza historial; los chats con JID `@lid` se resuelven al
  teléfono con el mapeo LID→teléfono persistido por Baileys.
- **Gmail con OAuth**: `GMAIL_CLIENT_ID/SECRET/REFRESH_TOKEN` renuevan el access token con
  caché; `GMAIL_TOKEN` queda como alternativa estática. El adaptador ignora `SENT`, el propio
  buzón y `+alias`, y correos automáticos/rebotes/listas para evitar bucles.
- **Auditoría**: cada clasificación, herramienta, respuesta humana, envío y decisión de identidad
  se registra en `action_logs` (o en `contacts.identity_details`).

Flujo de un mensaje:

```
canal -> adaptador + deduplicación por external_id -> cola Redis (o directo si sync)
-> worker: JEV clasifica -> orquestador: ignorar no_consulta / escalar o elegir agente
-> identidad: reutilizar o crear contacto (canales consolidados)
-> agente elige y ejecuta herramienta (del CRM o externa simulada)
-> respuesta persistida, publicada y entregada por canal
-> si escala: ticket con prioridad + SLA, aviso al supervisor y entrada en cola priorizada
-> auditoría de cada paso
```
