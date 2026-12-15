# CRM Inteligente — Presentación (5 láminas)

Versión PDF: [`PRESENTACION.pdf`](PRESENTACION.pdf) · Fuente HTML: [`presentacion.html`](presentacion.html)
· Diagrama: [`ARQUITECTURA.mmd`](ARQUITECTURA.mmd)

## Lámina 1 — Portada

**CRM Inteligente**
Atención al cliente centralizada, automatizada y medible con clasificación por IA, agentes que
ejecutan acciones y colaboración humano–máquina.

- JEV: Clef-Flash 9B local (API Jev/SystemOne)
- Agentes con 6 herramientas
- FastAPI + WebSockets
- PostgreSQL + pgvector
- Redis: cola y pub/sub
- Ollama: embeddings y modelo de los agentes

Repositorio: `github.com/alosslessdev/crm-inteligente` · Documentación en `docs/`.

## Lámina 2 — Problema y resultado esperado

**Problema**

- **Canales fragmentados**: WhatsApp, correo, redes y web por separado; sin historial centralizado.
- **Procesos manuales**: tareas repetitivas consumen al equipo y aumentan los tiempos de respuesta.
- **Datos sin aprovechar**: la información de clientes no se transforma en tendencias ni decisiones.

**Outcome**

- **Centralización multi-canal**: un historial por cliente; integración de WhatsApp, Gmail y web.
- **Automatización con agentes**: JEV clasifica y los agentes ejecutan acciones.
- **Colaboración IA–humano**: derivación a bandeja humana y respuesta al cliente en tiempo real.
- **Análisis para decidir**: dashboards con 8 KPIs.

Indicadores: respuesta en 1–2 s en el chat · 40 casos etiquetados para evaluar JEV · 76 + 5
pruebas automatizadas · 3 servicios locales supervisados.

## Lámina 3 — Arquitectura

Cuatro capas: presentación, comunicación, inteligencia artificial y datos.
Ver el diagrama en `ARQUITECTURA.mmd` y la lámina 3 del PDF.

Correcciones aplicadas respecto al diagrama conceptual inicial:

1. El dashboard consume el API Gateway (`/api/analytics/summary`), no lee PostgreSQL directo.
2. La intervención humana devuelve la respuesta al cliente por WebSocket y por su canal.
3. Redis (cola y pub/sub) y el Vector Store (`knowledge_docs.embedding` con pgvector) son explícitos.

Servicios: `crm-server` (:8000), `crm-worker`, `clef-server` (:8081), Ollama (:11434),
PostgreSQL 17 + pgvector (:5432), Redis 7 (:6379).

## Lámina 4 — JEV y agentes

1. **Entra un mensaje** → adaptador de canal, deduplicación por `external_id` y cola Redis.
2. **JEV clasifica** con el modelo de decisiones Clef-Flash 9B local: intención, categoría,
   prioridad, tipo de solicitud, confianza, agente sugerido y probabilidad de escalado.
3. **El orquestador decide** agente (ejecutor · soporte · ventas) o derivación a humano
   (confianza baja, intención sensible o probabilidad `noul ≥ 0.7`).
4. **El agente actúa**: elige herramienta, la ejecuta, audita el paso y responde.

Herramientas: `consultar_pedido`, `actualizar_contacto`, `crear_solicitud`,
`consultar_solicitud`, `consultar_base_conocimiento`, `registrar_oportunidad`.

Evaluación de JEV (40 casos etiquetados): accuracy 0.85 · Macro F1 0.902 · recall de escalado
1.00 · 0.78 s por decisión en GPU (34–43 s en CPU). Barrido del umbral `noul`: meseta entre 0.65
y 0.95 con precisión 0.80 y recall 1.0.

## Lámina 5 — Demo, verificación y estado

**Verificado en ejecución**

- Chat completo en 1–2 s (cola Redis → worker → JEV → agente → WebSocket).
- Handoff humano: bandeja → respuesta y cierre con CSAT → mensaje al chat del cliente.
- Dashboard con 8 KPIs y 5 gráficos, incluido el tiempo medio de clasificación de JEV.
- PostgreSQL 17 + pgvector (`vector(768)`) y Redis con cola y pub/sub.
- 76 pruebas unitarias + 5 de infraestructura contra servicios reales.
- Docker con opencode y JEV verificado dentro del contenedor.

**Pendiente y próximos pasos**

- Credenciales reales de WhatsApp y Gmail (adaptadores listos y probados con payloads reales;
  falta app de Meta + webhook HTTPS y OAuth de Gmail + Pub/Sub con `users.watch`).
- Endurecimiento: firma `X-Hub-Signature-256`, validación OIDC de Pub/Sub, renovación del watch
  y del token OAuth.
- Producción: rate limiting y paginación, migraciones con Alembic, multi-tenant y retención.
- Evaluación: ampliar el conjunto etiquetado (hoy 40 casos).
