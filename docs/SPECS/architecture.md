# Arquitectura técnica

Resumen de la arquitectura del sistema. Detalle por módulo en [`docs/ARQUITECTURA.md`](../ARQUITECTURA.md)
y diagrama en [`docs/ARQUITECTURA.mmd`](../ARQUITECTURA.mmd).

## Capas

| Capa | Implementación |
|---|---|
| Presentación | `web/` (SPA sin build: dashboard, contactos, bandeja, chat, conocimiento, auditoría) |
| Comunicación | `app/main.py` (API REST), `/ws` (WebSocket), `app/channels.py` (adaptadores de canal) |
| Inteligencia | `app/jev.py` (clasificador JEV), `app/orchestrator.py`, `app/agents.py` (agentes con herramientas), `app/rag.py`, `app/llm_provider.py` |
| Intervención humana | `GET/POST /api/tickets/...` y bandeja en la UI, con respuesta de vuelta al cliente por su canal |
| Datos | `app/db.py` (PostgreSQL+pgvector o SQLite), `ActionLog` (auditoría), `KnowledgeDoc` (vectores), `app/queue.py` y `app/events.py` (Redis) |

## Procesos

- `crm-server` (puerto 8000): gateway REST + WebSocket, dashboard y API del agente.
- `crm-worker` (sin puerto): consume la cola Redis y ejecuta JEV + agentes.
- `clef-server` (puerto 8081): Clef-Flash 9B local (Jev/SystemOne).
- Ollama (puerto 11434): embeddings y modelo de los agentes.
- PostgreSQL + pgvector (puerto 5432): datos del CRM y vectores.
- Redis (puerto 6379): cola de trabajos y bus de eventos.

## Puertos

| Proceso | Puerto | Función |
|---|---|---|
| crm-server | 8000 | Gateway REST + WebSocket |
| clef-server | 8081 | Clef-Flash 9B local |
| Ollama | 11434 | Embeddings y modelo de agentes |
| PostgreSQL + pgvector | 5432 | Datos y vectores |
| Redis | 6379 | Cola y pub/sub |
| crm-worker | — | Sin puerto propio |

## Stack

- Backend: FastAPI, SQLAlchemy, PostgreSQL con pgvector o SQLite, Redis.
- Inferencia JEV: Clef (Jev/SystemOne), opencode, API compatible OpenAI, modo heurístico.
- Embeddings: Ollama (`nomic-embed-text`), API compatible OpenAI o respaldo determinista con hashing.
- Frontend: vanilla JS servido como archivos estáticos.
- Pruebas: pytest (76 unitarias + 5 de infraestructura).

## Decisiones

- **Clef para JEV**: Clef/Clef-Flash son modelos de decisión que reciben un esquema de preguntas
  tipadas y devuelven probabilidades, sin generar texto. Esto da salida estructurada y verificable
  para la clasificación y permite calibrar el escalado con la probabilidad de la respuesta `noul`.
  Los agentes ejecutores sí necesitan un modelo generativo, por eso los motores se separan
  (`JEV_ENGINE=clef` clasifica, `AGENT_ENGINE=openai` ejecuta).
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
- **Auditoría**: cada clasificación, herramienta, respuesta humana y envío se registra en
  `action_logs` con payload y resultado.

Flujo de un mensaje:

```
canal -> adaptador + deduplicación por external_id -> cola Redis (o directo si sync)
-> worker: JEV clasifica -> orquestador: escalar o elegir agente
-> agente elige y ejecuta herramienta -> respuesta persistida, publicada y entregada por canal
-> auditoría de cada paso
```
