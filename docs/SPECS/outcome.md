# Outcome

## Problema

Los mensajes de clientes llegan por canales distintos (web, WhatsApp, correo, Instagram y otros)
y se atienden de forma fragmentada: no hay clasificación automática, no hay trazabilidad común
y los casos que requieren criterio humano no se escalan de forma consistente. El CRM debe
centralizar esos canales, clasificar cada mensaje con JEV, ejecutar acciones mediante agentes
con herramientas, derivar a un humano los casos que no puede resolver, mantener contactos e
historial y mostrar métricas de atención en dashboards.

## Resultado esperado

- Un único punto de entrada para mensajes de cualquier canal soportado, con deduplicación por
  `external_id`.
- Cada mensaje entrante se clasifica con JEV (intención, categoría, prioridad, tipo de
  solicitud, confianza, entidades, agente sugerido) y se registra con su clasificación. Lo que
  no es consulta ni reclamo (`tipo_solicitud=no_consulta`) no genera respuesta.
- El orquestador decide entre respuesta automática (agente ejecutor, soporte o ventas) y
  escalado a humano según la política de escalado.
- Los agentes ejecutan herramientas concretas sobre los datos del CRM (pedidos, contacto,
  solicitudes, base de conocimiento, oportunidades) y sobre sistemas externos simulados (ERP,
  envíos, pagos, CRM externo), y redactan la respuesta.
- Un cliente que escribe por web, WhatsApp o correo se consolida en **un solo contacto** usando
  identificadores y detalles del cliente (nombre normalizado único y sin conflictos).
- Los casos escalados generan un ticket con **prioridad y SLA**, entran en una **cola
  priorizada** (primero lo que incumple el SLA), generan **avisos internos** para el equipo
  humano, se atienden en la bandeja humana y se cierran con respuesta al cliente por su canal
  y CSAT.
- Los contactos centralizan datos, historial, pedidos y solicitudes.
- Los dashboards muestran KPIs (primera respuesta, resueltos por IA, escalados, CSAT) y series
  por canal, intención, acción y estado de ticket.
- Auditoría completa de cada decisión, herramienta, envío y resolución de identidad.

## Valor para el usuario

- Atención unificada: el cliente recibe respuesta por el mismo canal por el que escribió y su
  historial no se duplica entre canales.
- Menor tiempo de primera respuesta y mayor proporción de casos resueltos automáticamente.
- Escalado seguro: los casos sensibles o de baja confianza llegan a un humano con contexto,
  prioridad y compromiso de respuesta (SLA) visibles.
- Trazabilidad: historial, auditoría, decisión de identidad y métricas por canal e intención.
- Extensibilidad: añadir un canal es registrar un adaptador; cambiar el modelo de embeddings
  no cambia la interfaz de recuperación; las herramientas externas simuladas se sustituyen sin
  cambiar la interfaz de los agentes.

## Alcance

- Centralización de canales: web (WebSocket), **Gmail** (OAuth con refresh, `users.watch`
  `INBOX,SPAM`, Pub/Sub Push o Pull, respuestas en el mismo hilo), **WhatsApp** (Baileys por QR
  con puente local y Meta Cloud API) y canal genérico con payload normalizado.
- Clasificación JEV con cuatro motores: `opencode` (por defecto), `clef` (Clef-Flash 9B local,
  opcional), `openai` y `heuristico` (respaldo determinista); el motor del clasificador
  (`JEV_ENGINE`) es independiente del de los agentes (`AGENT_ENGINE`).
- Agentes ejecutores con 10 herramientas: 6 sobre las tablas del CRM y 4 simuladas contra
  sistemas externos (ERP, transportadora, pasarela de pago, CRM externo).
- Identidad del cliente entre canales (`app/identity.py`).
- Intervención humana: tickets con prioridad, SLA, cola priorizada, avisos internos
  (`notifications` + `/ws/staff`), asignación, respuesta y resolución con CSAT.
- Directorio de contactos con historial, pedidos y solicitudes.
- Base de conocimiento RAG con pgvector y embeddings reales (`nomic-embed-text`/768 dims, con
  respaldo determinista).
- Dashboards de analítica y auditoría.
- Cola Redis con worker, reintentos y pub/sub; modo síncrono cuando no hay Redis.
- Evaluación del clasificador sobre 40 mensajes etiquetados y CI en Python 3.11/3.12.

## Fuera de alcance

- Despliegue productivo multi-tenant, rate limiting, paginación y políticas de retención de
  datos personales.
- Escalado horizontal de workers detrás de un balanceador (el pub/sub ya está implementado).
- Integraciones reales con ERP, transportadoras, pasarelas de pago o un CRM externo: se
  demuestran con herramientas simuladas, deterministas y marcadas con su origen.
- Endurecimiento de webhooks de terceros: firma `X-Hub-Signature-256` de Meta Cloud API y
  validación OIDC de Pub/Sub (hoy se usa token propio en el webhook).
- Otros canales sociales (Instagram, Facebook) sin adaptador implementado.
- Autenticación avanzada más allá de token HMAC firmado y roles `admin`, `agente`,
  `supervisor`.
