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
  solicitud, confianza, entidades, agente sugerido) y se registra con su clasificación.
- El orquestador decide entre respuesta automática (agente ejecutor, soporte o ventas) y
  escalado a humano según la política de escalado.
- Los agentes ejecutan herramientas concretas sobre los datos del CRM (pedidos, contacto,
  solicitudes, base de conocimiento, oportunidades) y redactan la respuesta.
- Los casos escalados generan un ticket, se atienden en la bandeja humana y se cierran con
  respuesta al cliente por su canal y CSAT.
- Los contactos centralizan datos, historial, pedidos y solicitudes.
- Los dashboards muestran KPIs (primera respuesta, resueltos por IA, escalados, CSAT) y series
  por canal, intención, acción y estado de ticket.
- Auditoría completa de cada decisión, herramienta y envío.

## Valor para el usuario

- Atención unificada: el cliente recibe respuesta por el mismo canal por el que escribió.
- Menor tiempo de primera respuesta y mayor proporción de casos resueltos automáticamente.
- Escalado seguro: los casos sensibles o de baja confianza llegan a un humano con contexto.
- Trazabilidad: historial, auditoría y métricas por canal e intención.
- Extensibilidad: añadir un canal es registrar un adaptador; cambiar el modelo de embeddings
  no cambia la interfaz de recuperación.

## Alcance

- Centralización de canales web, WhatsApp, correo (Gmail) y canales genéricos con payload
  normalizado.
- Clasificación JEV con cuatro motores: `clef`, `opencode`, `openai`, `heuristico`.
- Agentes ejecutores con herramientas sobre las tablas del CRM.
- Intervención humana: tickets, asignación, respuesta y resolución con CSAT.
- Directorio de contactos con historial, pedidos y solicitudes.
- Base de conocimiento RAG con pgvector (o SQLite/JSON como respaldo).
- Dashboards de analítica y auditoría.
- Cola Redis opcional con worker y pub/sub de respuestas.

## Fuera de alcance

- Despliegue productivo multi-tenant y políticas de retención de datos.
- Escalado horizontal de workers detrás de un balanceador (el pub/sub ya está implementado).
- Modelos de embeddings reales (se usa TF-IDF con hashing como respaldo determinista).
- Envío real por canales externos sin credenciales configuradas (se registra como omitido).
- Autenticación avanzada más allá de token HMAC firmado y roles `admin`, `agente`, `supervisor`.
