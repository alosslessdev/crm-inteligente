# CRM Inteligente

CRM de demostración para el proyecto semestral: centraliza mensajes de varios canales, **JEV**
clasifica cada mensaje con un modelo, los agentes ejecutan acciones con herramientas, los casos
que no puede resolver pasan a un humano y las métricas de atención se muestran en dashboards.

- Inferencia: **JEV** con motor seleccionable (`JEV_ENGINE`): **opencode** por defecto
  (`opencode/deepseek-v4.1-flash-free`), **Clef** (modelo de decisiones con API Jev/SystemOne,
  servible en local), cualquier API compatible con OpenAI (Ollama, vLLM…) o modo sin modelo para
  pruebas. `JEV_ENGINE` y `AGENT_ENGINE` son independientes.
- Embeddings: **Ollama** (`nomic-embed-text`), API compatible con OpenAI o respaldo determinista.
  El arranque alinea la columna `vector(N)` de pgvector con la dimensión del modelo y recalcula
  los vectores si cambia.
- Colas: **Redis** para procesar los mensajes entrantes en un worker y para difundir las
  respuestas entre procesos (pub/sub); sin Redis el procesamiento ocurre en el proceso de API.

## Inicio rápido (SQLite, sin servicios externos)

```bash
python -m pip install -r requirements.txt
python -m uvicorn app.main:app --reload
```

Abrir <http://127.0.0.1:8000>. La base se crea y se siembra sola en `data/crm.db`.

## Inicio rápido (PostgreSQL + pgvector + Redis + worker)

```bash
docker compose up --build          # postgres, redis, API y worker
```

O con servicios locales:

```bash
export DATABASE_URL=postgresql+psycopg://postgres:crm@localhost:5432/crm
export REDIS_URL=redis://localhost:6379/0
export QUEUE_BACKEND=redis
python -m uvicorn app.main:app --reload     # API
python -m app.worker                        # worker de cola (otro proceso)
```

En modo cola, `POST /api/chat` y los webhooks devuelven `{"queued": true, "conversation_id": …}`;
la respuesta llega al cliente por WebSocket (o por el canal externo) cuando el worker termina.
`GET /api/health` informa el backend de cola y si pgvector está activo.

> En Docker el motor por defecto es `JEV_ENGINE=opencode`: el binario se instala en la imagen
> durante el build. Para usar Ollama u otra API compatible, define `LLM_BASE_URL`.
> Ver `docs/DOCKER.md`.

Usuarios demo (contraseña `demo1234`): `admin@crm.demo` (admin), `agente@crm.demo` (agente),
`supervisor@crm.demo` (supervisor). La ventana de **Chat del cliente** es pública.

## Arquitectura

Diagrama de alto nivel: [`docs/ARQUITECTURA.mmd`](docs/ARQUITECTURA.mmd) (Mermaid) y el detalle
por módulo en [`docs/ARQUITECTURA.md`](docs/ARQUITECTURA.md).

| Proceso | Puerto | Función |
|---|---|---|
| `crm-server` | 8000 | Gateway REST + WebSocket, dashboard y API del agente |
| `crm-worker` | — | Consume la cola Redis y ejecuta JEV + agentes |
| `clef-server` | 8081 | Clef-Flash 9B local (Jev/SystemOne); **opcional** (solo con `JEV_ENGINE=clef`) |
| Ollama | 11434 | Embeddings y modelo de los agentes |
| PostgreSQL + pgvector | 5432 | Datos del CRM y vectores |
| Redis | 6379 | Cola de trabajos y bus de eventos |

## Flujo de un mensaje

```
canal (web / whatsapp / email / instagram)
  → adaptador del canal + deduplicación por external_id
  → cola Redis (o procesamiento directo si QUEUE_BACKEND=sync)
  → worker: JEV clasifica (intención, categoría, prioridad, tipo de solicitud, confianza,
            entidades, agente sugerido)
  → orquestador: escalar a humano | elegir agente (ejecutor | soporte | ventas)
  → el agente elige una herramienta y la ejecuta:
       consultar_pedido · actualizar_contacto · crear_solicitud · consultar_solicitud
       consultar_base_conocimiento (RAG con pgvector) · registrar_oportunidad
  → respuesta persistida, publicada en Redis y entregada por el canal
  → auditoría de cada paso
```

Pruebas rápidas en el chat: `¿Cuánto cuesta el plan Pro?`, `¿Dónde está mi pedido PED-1042?`,
`¿Cuál es la política de devoluciones?`, `Quiero devolver el producto`, `Quiero hablar con un humano`.
Los casos escalados aparecen en **Bandeja humana**; al responder y resolver, el mensaje llega al
cliente por su canal y el ticket se cierra con CSAT.

## Endpoints principales

| Método | Ruta | Descripción |
|---|---|---|
| POST | `/api/auth/login` | Token firmado HMAC |
| POST | `/api/chat` | Mensaje del chat web; devuelve `ws_ticket` (y `queued` en modo cola) |
| GET/POST | `/api/channels/{channel}/webhook` | Verificación y mensajes de canales externos |
| GET | `/api/contacts`, `/api/contacts/{id}` | Directorio, historial, pedidos y solicitudes |
| GET | `/api/conversations/{id}?ticket=…` | Historial (token de usuario o de invitado) |
| GET/POST | `/api/tickets`, `/api/tickets/{id}/reply`, `/assign`, `/resolve` | Intervención humana |
| GET | `/api/tickets/queue` | Cola priorizada del equipo humano (SLA incumplido primero) |
| GET/POST | `/api/notifications`, `/api/notifications/{id}/read`, `/read-all` | Avisos del equipo humano dentro del CRM |
| WS | `/ws/staff?token=…` | Avisos de escalado en tiempo real para el equipo |
| GET | `/api/analytics/summary` | KPIs y series para los gráficos |
| GET/POST | `/api/knowledge` | Documentos RAG (POST solo admin) |
| GET | `/api/audit` | Registro de decisiones, herramientas y envíos |
| GET | `/api/health` | Motor JEV, canales, cola y estado de pgvector |
| GET | `/api/queue/status` | Trabajos pendientes y fallidos |
| WS | `/ws?ticket=…` | Respuestas en tiempo real |

Documentación interactiva: <http://127.0.0.1:8000/docs>.

## Configuración

Copiar `.env.example` a `.env` y exportar las variables necesarias. Las relevantes:

- `DATABASE_URL`: PostgreSQL con pgvector; sin valor se usa SQLite.
- `REDIS_URL`, `QUEUE_BACKEND` (`redis` | `sync`), `WORKER_MAX_ATTEMPTS`.
- `EMBEDDINGS_BACKEND` (`auto` | `ollama` | `openai` | `hash`), `EMBEDDINGS_MODEL`,
  `EMBEDDINGS_BASE_URL`, `EMBEDDINGS_API_KEY`.
- `VECTOR_DIM` (256): dimensión del respaldo con hashing. Si el modelo devuelve otra dimensión,
  el arranque recrea la columna `vector(N)` y recalcula los embeddings; también se puede forzar
  con `python scripts/reindex_embeddings.py --recreate --dimension 768`.
- `JEV_ENGINE` (`opencode` | `openai` | `clef` | `heuristico`), `JEV_MODEL`, `JEV_TIMEOUT`,
  `OPENCODE_BIN` (p. ej. `/home/asdf/.opencode/bin/opencode` si no está en `PATH`),
  `OPENCODE_WORKDIR`. `JEV_ENGINE` rige solo al clasificador JEV.
- `AGENT_ENGINE` (`opencode` | `openai`; si no se define usa `JEV_ENGINE`), `LLM_BASE_URL`,
  `LLM_API_KEY`, `LLM_MODEL`: motor de los agentes / API compatible con OpenAI.
- `ESCALATION_CONFIDENCE` (0.62) y `RAG_MIN_SCORE` (0.16).
- `SLA_MINUTOS_ALTA` (15), `SLA_MINUTOS_MEDIA` (240) y `SLA_MINUTOS_BAJA` (1440): compromiso de
  respuesta del equipo humano según la prioridad del caso.
- `WHATSAPP_PROVIDER` (`meta` | `baileys`), `WHATSAPP_BRIDGE_URL`, `WHATSAPP_BRIDGE_TOKEN`,
  `WHATSAPP_TOKEN`, `WHATSAPP_PHONE_ID`, `WHATSAPP_VERIFY_TOKEN`, `GMAIL_CLIENT_ID`,
  `GMAIL_CLIENT_SECRET`, `GMAIL_REFRESH_TOKEN`, `GMAIL_TOPIC`, `GMAIL_TOKEN`.
- `CHANNEL_WEBHOOK_TOKEN`, `SECRET_KEY`.

## Pruebas

```bash
python -m pytest -q                     # 117 passed, 7 skipped (SQLite, sin cola ni modelo)
JEV_INTEGRATION=1 python -m pytest -q -k opencode   # JEV real con opencode

# Integración contra PostgreSQL+pgvector y Redis reales
CRM_INFRA=1 \
DATABASE_URL=postgresql+psycopg://postgres:crm@localhost:5432/crm_test \
REDIS_URL=redis://localhost:6379/1 \
QUEUE_BACKEND=redis \
python -m pytest -q tests/test_infra.py

# E2E de WhatsApp real con las dos sesiones Baileys (usuario → CRM → respuesta)
CRM_INFRA=1 DATABASE_URL=postgresql+psycopg://postgres:crm@localhost:5432/crm \
python -m pytest -q tests/test_whatsapp_e2e.py
```

Las pruebas de infraestructura verifican la extensión `vector`, el tipo de columna, el índice
ivfflat, la recuperación por similitud, el ciclo completo cola → worker → publicación en Redis,
los reintentos del worker y la analítica sobre PostgreSQL.

## Evaluación de JEV

Conjunto de 40 mensajes etiquetados (`data/evaluation/jev_dataset.jsonl`) y evaluador:

```bash
python scripts/evaluate_jev.py --engine opencode     # métricas con el modelo real
python scripts/evaluate_jev.py --engine heuristico    # línea base sin modelo
```

Genera `reports/jev_evaluation.json` y `reports/jev_evaluation.md` con precisión, recall y F1 por
intención, matriz de confusión, métricas de escalado y un barrido de umbrales.
Detalle en `docs/EVALUACION_JEV.md`.

## JEV con Clef local (opcional; modelo de decisiones)

Clef es el modelo de decisiones de Cloudflare: recibe el mensaje y un esquema de preguntas
tipadas y devuelve probabilidades por opción, sin generar texto. Se sirve en local con
`llama.cpp` y expone la API Jev/SystemOne (`POST /v1/systemone`). El motor por defecto es
`opencode` (sin GPU local); levanta Clef solo si necesitas inferencia local/offline, porque
consume batería/GPU. El servicio `clef-server` puede quedar detenido y se reactiva con
`o2ctl services restart clef-server` (o `scripts/run_clef_local.sh --gpu`).

```bash
scripts/run_clef_local.sh --gpu      # descarga el GGUF, compila llama.cpp con CUDA y arranca
export JEV_ENGINE=clef
export CLEF_BASE_URL=http://127.0.0.1:8081/v1/systemone
```

Latencia medida con el esquema completo del CRM (6 preguntas, 1101 tokens) en un RTX 3060 de 6 GB:

| | CPU | GPU (28 capas) |
| --- | --- | --- |
| Decisión | 34–43 s | **1,0–2,1 s** |
| 2 peticiones simultáneas | 33,6 s / 56,1 s | 0,92 s / 1,81 s |

Los agentes ejecutores sí necesitan un modelo generativo (para elegir herramienta y redactar), así
que los motores son independientes: `JEV_ENGINE` elige el clasificador (p. ej. `opencode` o
`clef`) y `AGENT_ENGINE` el de los agentes (p. ej. `openai` con `LLM_BASE_URL` apuntando a Ollama
local). Detalle y requisitos de hardware de Clef en `docs/CLEF_LOCAL.md`.

Resultados de la evaluación de JEV con este modelo sobre las 40 muestras etiquetadas: accuracy
0.8500, Macro F1 0.9020 y recall de escalado 1.0 (no se pierde ningún caso que necesite humano).
Ver `docs/EVALUACION_JEV.md`.

## Canales

| Canal | Entrada | Salida |
|---|---|---|
| `web` | `POST /api/chat` | WebSocket |
| `whatsapp` | Payload de WhatsApp Business Cloud API, del puente Baileys o payload normalizado | Graph API si hay `WHATSAPP_TOKEN` + `WHATSAPP_PHONE_ID`; con `WHATSAPP_PROVIDER=baileys` responde por el puente local (ver `docs/WHATSAPP_BAILEYS.md`) |
| `email` / `gmail` | Notificación Pub/Sub de Gmail (Push o Pull) o payload normalizado | Gmail API con OAuth y refresh automático; la respuesta mantiene el hilo (`In-Reply-To`, `References`, `threadId`); ver `docs/GMAIL_SETUP.md` |
| otros | Payload normalizado `{"external_id","text","contact"}` | Sin envío; queda registrado |

`python scripts/check_channels.py --dry-run` muestra la petición HTTP que se enviaría por cada
canal, sin hacer ninguna llamada. Con credenciales, `python scripts/check_channels.py` envía un
mensaje de prueba real. Detalle en `docs/CANALES.md`.

## Límites del MVP

Los agentes y el worker corren en un solo proceso cada uno; el envío por canales externos requiere
credenciales. Para producción quedan: rate limiting y paginación, migraciones con Alembic,
multi-tenant y retención de datos, endurecimiento de webhooks (firma de Meta y validación OIDC de
Pub/Sub), varios workers con despliegue horizontal (pub/sub ya está implementado) y sustituir las
integraciones externas simuladas (ERP, envíos, pagos, CRM externo) por APIs reales.

## Presentación y documentación

- Presentación (PPTX 6 láminas, 16:9; PDF/HTML 5 láminas): [`docs/PRESENTACION.pptx`](docs/PRESENTACION.pptx),
  [`docs/PRESENTACION.pdf`](docs/PRESENTACION.pdf), [`docs/presentacion.html`](docs/presentacion.html)
  y [`docs/PRESENTACION.md`](docs/PRESENTACION.md).
- Especificaciones: [`docs/SPECS/`](docs/SPECS/README.md) · Arquitectura:
  [`docs/ARQUITECTURA.md`](docs/ARQUITECTURA.md) · Guía de entrega: [`ENTREGA.md`](ENTREGA.md).
