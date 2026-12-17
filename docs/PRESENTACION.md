# CRM Inteligente — Presentación (PPTX 6 láminas, 16:9)

Versión editable (PPTX, 6 láminas): [`PRESENTACION.pptx`](PRESENTACION.pptx) · Versión PDF
(5 láminas): [`PRESENTACION.pdf`](PRESENTACION.pdf) · Fuente HTML (5 láminas):
[`presentacion.html`](presentacion.html) · Diagrama: [`ARQUITECTURA.mmd`](ARQUITECTURA.mmd)

## Lámina 1 — Portada

**CRM Inteligente**
Atención al cliente centralizada, automatizada y medible con clasificación por IA, agentes que
ejecutan acciones y colaboración humano–máquina.

- JEV: Clef-Flash 9B local (API Jev/SystemOne)
- Agentes con 10 herramientas (6 sobre el CRM + 4 externas simuladas)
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

- **Centralización multi-canal**: un historial por cliente; integración de WhatsApp, Gmail y web,
  con identidad única entre canales.
- **Automatización con agentes**: JEV clasifica y los agentes ejecutan acciones (10 herramientas).
- **Colaboración IA–humano**: derivación a bandeja humana con prioridad, SLA, cola y avisos;
  respuesta al cliente en tiempo real.
- **Análisis para decidir**: dashboards con 8 KPIs.

Indicadores: respuesta en 1–2 s en el chat · 40 casos etiquetados para evaluar JEV · 120
pruebas pasando (7 opt-in) · 4 procesos locales supervisados.

## Lámina 3 — Arquitectura

Cuatro capas: presentación, comunicación, inteligencia artificial y datos.
Ver el diagrama final en `ARQUITECTURA.mmd` y el resumen en `ARQUITECTURA.md`.

Correcciones aplicadas respecto al diagrama conceptual inicial:

1. El dashboard consume el API Gateway (`/api/analytics/summary`), no lee PostgreSQL directo.
2. La intervención humana devuelve la respuesta al cliente por WebSocket y por su canal.
3. Redis (cola y pub/sub) y el Vector Store (`knowledge_docs.embedding` con pgvector) son explícitos.
4. Autenticación y roles (`admin`, `agente`, `supervisor`) en el gateway.
5. Worker explícito (`crm-worker`), bus de eventos y canales reales (web, Gmail + Pub/Sub,
   WhatsApp Baileys) con filtros anti-bucle.
6. Identidad del cliente entre canales, sistemas externos simulados y cola humana con SLA y
   avisos internos (`notifications` + `/ws/staff`).

Servicios: `crm-server` (:8000), `crm-worker`, `clef-server` (:8081), `wa-bridge` (:8091) y
`wa-bridge-user` (:8092, opcional), Ollama (:11434), PostgreSQL 17 + pgvector (:5432), Redis 7
(:6379).

## Lámina 4 — JEV y agentes

1. **Entra un mensaje** → adaptador de canal, deduplicación por `external_id` y cola Redis.
2. **JEV clasifica** con el modelo de decisiones Clef-Flash 9B local: intención, categoría,
   prioridad, tipo de solicitud, confianza, agente sugerido y probabilidad de escalado.
3. **El orquestador decide** agente (ejecutor · soporte · ventas) o derivación a humano
   (confianza baja, intención sensible o probabilidad `noul ≥ 0.7`); lo que no es consulta ni
   reclamo (`no_consulta`) no se responde.
4. **El agente actúa**: consolida la identidad del cliente entre web/WhatsApp/correo, elige
   herramienta, la ejecuta, audita el paso y responde por el canal.

Herramientas (10): `consultar_pedido`, `actualizar_contacto`, `crear_solicitud`,
`consultar_solicitud`, `consultar_base_conocimiento`, `registrar_oportunidad` + 4 simuladas:
`consultar_erp`, `consultar_envio`, `generar_pago`, `sincronizar_crm_externo`.

Evaluación de JEV (40 casos etiquetados): accuracy 0.85 · Macro F1 0.902 · recall de escalado
1.00 · 0.78 s por decisión en GPU (34–43 s en CPU). Barrido del umbral `noul`: meseta entre 0.65
y 0.95 con precisión 0.80 y recall 1.0.

Suite automatizada: 120 pruebas pasando y 7 opt-in omitidas (127 en total).

## Lámina 5 — AI Development Log

Resumen de `AI_DEVELOPMENT_LOG.md` (18 entradas, 08–16 dic 2026):

- **Humano**: peticiones, decisiones, OAuth en Google Cloud y Gmail, escaneo de QR de WhatsApp y
  merge commits de PR (`alosslessdev`).
- **Agente**: código, docs y PPTX con asistentes/subagentes, ramas y commits convencionales,
  registrados en `AI_DEVELOPMENT_LOG.md`, `CHANGELOG.md` y `docs/SPECS/ai-log.md`.
- **Fases**: base (08–09), datos/IA (10–12), documentación (13–14), canales reales (15) y
  cierre/endurecimiento (16).
- **Verificación por hito**: pytest, Gmail real y E2E de WhatsApp, evaluación JEV con 40 casos,
  UI en navegador y CI GitHub Actions en Python 3.11/3.12.

## Lámina 6 — Números de entrega

- **Issues**: 7/7 cerrados (2 humano · 5 agente).
- **Commits identificables**: 71 = 17 humano (merge commits de PR) + 54 agente (commits de
  desarrollo/rama con mensajes convencionales).
- **Pull requests**: 17/17 mergeados, cada PR con rama propia y merge commit.
- **Método**: `git rev-list --count HEAD`, `gh issue list --state all`, `gh pr list --state all`
  (al cierre del 16 dic 2026, incluye el PR de la presentación).

## Estado verificado y próximos pasos (contexto)

**Verificado en ejecución**

- Chat completo en 1–2 s (cola Redis → worker → JEV → agente → WebSocket).
- **Canales reales**: Gmail (OAuth + watch `INBOX,SPAM` + Pub/Sub, respuesta en el mismo hilo,
  rebotes ignorados) y WhatsApp con Baileys (dos sesiones, E2E usuario 63140303 → CRM 63140302
  → respuesta).
- **Colaboración IA–humano**: identidad única entre web/WhatsApp/correo; handoff con prioridad y
  SLA, cola priorizada, avisos en la campanita y por `/ws/staff`, CSAT.
- **Agentes**: 10 herramientas (6 sobre el CRM + 4 externas simuladas); dashboard con 8 KPIs y
  5 gráficos.
- **Persistencia real**: PostgreSQL 17 + pgvector (`vector(768)`), Redis con cola y pub/sub,
  Clef-Flash 9B local con GPU.
- **Pruebas**: 120 pasando (7 opt-in de infraestructura/E2E) — identidad, SLA, Gmail, Baileys,
  infraestructura real y E2E de WhatsApp; CI en Python 3.11/3.12.

**Pendiente y próximos pasos**

- Endurecimiento de canales: firma `X-Hub-Signature-256` de Meta, validación OIDC de Pub/Sub y
  dominio HTTPS propio (el túnel temporal es solo demo). El token OAuth y el watch de Gmail ya
  se renuevan automáticamente.
- Producción: rate limiting y paginación, migraciones con Alembic, multi-tenant y retención de
  datos.
- Integraciones reales: sustituir ERP, envíos, pagos y CRM externo simulados por APIs reales.
- Evaluación: ampliar el conjunto etiquetado (hoy 40 casos).

Repositorio: `github.com/alosslessdev/crm-inteligente` · rama `main` · PRs integrados ·
Documentación: README, `docs/ARQUITECTURA`, `docs/SPECS`.
