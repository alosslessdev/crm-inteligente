# Arquitectura del CRM inteligente

## Relación con el diagrama original

| Capa del diagrama | Implementación en este proyecto |
|---|---|
| Capa de presentación | `web/` (SPA sin build: dashboard, contactos, bandeja, chat, conocimiento, auditoría) |
| Capa de comunicación | `app/main.py` (API Gateway REST), `/ws` (WebSocket), `app/channels.py` (adaptadores de canal) |
| Capa de inteligencia artificial | `jev.py` (clasificador JEV), `orchestrator.py` (agente orquestador), `agents.py` (agentes con herramientas), `rag.py` (base de conocimiento), `llm_provider.py` (inferencia) |
| Intervención humana | `GET/POST /api/tickets/...` + bandeja en la UI, con respuesta de vuelta al cliente por su canal |
| Capa de datos | `db.py` (PostgreSQL/SQLite), `ActionLog` (auditoría), `KnowledgeDoc` (vector local), Redis/Colas en producción |

### Correcciones aplicadas al diagrama

1. Los dashboards **no leen la base directamente**: consumen `/api/analytics/summary`.
2. La intervención humana **cierra el ciclo**: humano → API → canal (WebSocket en web) → cliente,
   y el ticket pasa a `resuelto` con CSAT.
3. El estado de conversación es explícito (`Conversation.status`, `assigned_to`, historial en
   `Message`) y no depende de la memoria del proceso.
4. Las reglas de escalado están en `jev.escalation_policy`, no implicadas: confianza baja,
   intenciones `queja`, `cancelacion`, `dato_sensible`, `solicita_humano`, agente sugerido
   `humano` o `requiere_autorizacion`.
5. Cada decisión, herramienta y envío se registra en `ActionLog` con payload y resultado.

## JEV (clasificador)

`jev.classify()` devuelve un objeto normalizado:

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
| `source` | `opencode`, `openai` o `fallback_heuristico` |

Motores (`JEV_ENGINE`): `opencode` (CLI headless, modelo configurable), `openai` (API compatible)
y `heuristico` (reglas, solo para pruebas deterministas). Si el modelo falla, la clasificación
cae al respaldo y queda marcada como `fallback_heuristico`: nunca se presenta como JEV.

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

Invariantes de seguridad: un pedido solo se consulta si pertenece al contacto de la
conversación; la actualización de contacto solo acepta campos permitidos y valida el correo;
ninguna herramienta escribe fuera de las tablas del CRM.

## Modelo de datos

| Tabla | Responsabilidad |
|---|---|
| `users` | Autenticación y roles (`admin`, `agente`, `supervisor`) |
| `contacts` | Directorio centralizado: correo, teléfono, WhatsApp, canales, etiquetas |
| `conversations` | Estado de la conversación, canal, asignación y satisfacción |
| `messages` | Historial unificado, clasificación de cada mensaje y `external_id` único |
| `tickets` | Casos escalados, responsable, estado y cierre |
| `solicitudes` | Solicitudes creadas por los agentes (tipo, descripción, estado) |
| `action_logs` | Auditoría de JEV, agentes, herramientas, humanos y envíos |
| `knowledge_docs` | Documentos con vector TF-IDF de 256 dimensiones |
| `orders`, `opportunities` | Datos que los agentes consultan o crean |

## Canales

`app/channels.py` define adaptadores con tres responsabilidades: verificar el webhook
(`hub.challenge` de WhatsApp), normalizar el payload del proveedor a `InboundMessage` y enviar la
respuesta por la API del proveedor cuando hay credenciales. Un payload normalizado
(`external_id`, `text`, `contact`) funciona en cualquier canal, de modo que añadir un canal nuevo
es registrar un adaptador en `ADAPTERS`.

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
opencode real. Para el informe final se recomienda un conjunto de 30–50 mensajes etiquetados y
reportar precisión por intención, matriz de confusión y tasa de escalado por umbral.

## Paso a producción

- **Base vectorial**: sustituir el recuperador local por `pgvector`. Esquema mínimo:

```sql
CREATE EXTENSION IF NOT EXISTS vector;
ALTER TABLE knowledge_docs ADD COLUMN embedding vector(256);
CREATE INDEX ON knowledge_docs USING ivfflat (embedding vector_cosine_ops) WITH (lists = 100);
```

  La interfaz `rag.retrieve(db, query, k)` permanece igual; solo cambia la implementación.

- **Colas**: publicar mensajes entrantes en Redis/RabbitMQ y ejecutar los agentes en workers, con
  reintentos y `external_id` como clave de idempotencia.
- **Canales reales**: credenciales de WhatsApp Business Cloud API y Gmail con Pub/Sub; el webhook
  de verificación ya está implementado.
- **Tiempo real multi-worker**: reemplazar `ConnectionManager` por Redis pub/sub.
- **Seguridad**: HTTPS, `SECRET_KEY` real, rotación de tokens, permisos por tenant y
  cumplimiento de datos personales (consentimiento y retención de conversaciones).
