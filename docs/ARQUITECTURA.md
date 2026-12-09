# Arquitectura del CRM inteligente

## Relación con el diagrama original

| Capa del diagrama | Implementación en este proyecto |
|---|---|
| Capa de presentación | `web/` (SPA sin build: dashboard, contactos, bandeja, chat, conocimiento, auditoría) |
| Capa de comunicación | `app/main.py` (API Gateway REST), `/ws` (WebSocket), `/api/channels/{canal}/webhook` |
| Capa de inteligencia artificial | `llm.py` (clasificador), `orchestrator.py` (agente orquestador), `agents.py` (ejecutor/soporte/ventas), `rag.py` (base de conocimiento) |
| Intervención humana | `GET/POST /api/tickets/...` + bandeja en la UI, con respuesta de vuelta al cliente |
| Capa de datos | `db.py` (PostgreSQL/SQLite), `ActionLog` (auditoría), `KnowledgeDoc` (vector local), Redis/Colas en producción |

### Correcciones aplicadas al diagrama

1. Los dashboards **no leen la base directamente**: consumen `/api/analytics/summary`.
2. La intervención humana **cierra el ciclo**: humano → API → WebSocket → cliente, y el ticket
   pasa a `resuelto` con CSAT.
3. El estado de conversación es explícito (`Conversation.status`, `assigned_to`, historial en
   `Message`) y no depende de la memoria del proceso.
4. Las reglas de escalado están en `orchestrator.py`, no implicadas: confianza baja, intenciones
   `queja`, `cancelacion`, `dato_sensible`, `solicita_humano`, o fallo del agente.
5. Cada decisión y acción se registra en `ActionLog` con payload y resultado.

## Modelo de datos

| Tabla | Responsabilidad |
|---|---|
| `users` | Autenticación y roles (`admin`, `agente`, `supervisor`) |
| `contacts` | Directorio centralizado: correo, teléfono, WhatsApp, canales, etiquetas |
| `conversations` | Estado de la conversación, canal, asignación y satisfacción |
| `messages` | Historial unificado, clasificación de cada mensaje y `external_id` único |
| `tickets` | Casos escalados, responsable, estado y cierre |
| `action_logs` | Auditoría de clasificadores, agentes y humanos |
| `knowledge_docs` | Documentos con vector TF-IDF de 256 dimensiones |
| `orders`, `opportunities` | Datos que los agentes consultan o crean |

## Pipeline de atención

1. **Ingesta** — `POST /api/chat` o webhook de canal. `external_id` evita duplicar mensajes
   reenviados por WhatsApp/Gmail.
2. **Clasificación** — `llm.classify()` devuelve `intent, category, priority, confidence` y su
   origen (`llm` / `heuristico`). Con `LLM_BASE_URL` se usa un proveedor compatible con OpenAI;
   ante error se cae al clasificador determinístico.
3. **Decisión** — `orchestrator.process_inbound()` aplica la política de escalado y elige agente.
4. **Ejecución** — `agents.py`: consulta de pedidos, actualización de contacto, respuesta con RAG
   y creación de oportunidades comerciales. Todas las acciones son auditadas.
5. **Entrega** — mensaje saliente persistido y difundido por `ConnectionManager` a los WebSocket
   de la conversación.
6. **Intervención** — el agente humano toma el ticket, responde y lo resuelve asignando CSAT.

## Métricas del dashboard

| KPI | Definición |
|---|---|
| 1ª respuesta | Media de minutos entre el primer mensaje entrante y el primero saliente de cada conversación |
| Resueltos por IA | % de conversaciones no escaladas con al menos una respuesta del agente |
| Escalados | % de conversaciones con estado `escalada` |
| CSAT | Media de satisfacción (1–5) informada al cerrar casos |
| Series | mensajes diarios, canales, intenciones, acciones de agentes y estados de tickets |

## Evaluación del clasificador

`tests/test_crm.py::test_classifier_rules` funciona como conjunto mínimo etiquetado. Para el
informe final se recomienda ampliar a 30–50 mensajes reales y reportar precisión por intención,
matriz de confusión y tasa de escalado antes/después del umbral.

## Paso a producción

- **Base vectorial**: sustituir el recuperador local por `pgvector`. Esquema mínimo:

```sql
CREATE EXTENSION IF NOT EXISTS vector;
ALTER TABLE knowledge_docs ADD COLUMN embedding vector(256);
CREATE INDEX ON knowledge_docs USING ivfflat (embedding vector_cosine_ops) WITH (lists = 100);
```

  La interfaz `rag.retrieve(db, query, k)` permanece igual; solo cambia la implementación.

- **Colas**: publicar mensajes entrantes en Redis/RabbitMQ y ejecutar los agentes en workers,
  con reintentos y `_external_id` como clave de idempotencia.
- **Canales reales**: WhatsApp Business API (webhook verificado y plantillas aprobadas), Gmail
  API con `historyId`, y adaptadores nuevos detrás de `/api/channels/{canal}/webhook`.
- **Tiempo real multi-worker**: reemplazar `ConnectionManager` por Redis pub/sub o un gateway
  de WebSockets para que un mensaje publicado en un worker llegue a los clientes conectados a otro.
- **Seguridad**: HTTPS, `SECRET_KEY` real, rotación de tokens, permisos por tenant y
  cumplimiento de datos personales (consentimiento y retención de conversaciones).
