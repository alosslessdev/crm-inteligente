# Guion de presentación — 5 minutos totales

**Distribución:** 3:00 PPTX + 2:00 demo en vivo.

- **PPTX:** `docs/PRESENTACION.pptx` (6 láminas, 16:9).
- **App:** `http://127.0.0.1:8000` — usuario `supervisor@crm.demo` / contraseña `demo1234`.
- **WhatsApp de prueba:** usuario `63140303` escribe al CRM `63140302`.

## Antes de empezar

Deja abiertas, en este orden:

1. `docs/PRESENTACION.pptx` en la lámina 1.
2. App logueada, con **Dashboard** y **Bandeja** ya cargados.
3. Teléfono `63140303` con el chat al `63140302` listo (mensaje preparado, sin enviar).

No uses terminales delante del jurado. Si una demo en vivo falla, muestra la conversación ya respondida en la bandeja y continúa.

---

## Bloque 1 — PPTX (0:00–3:00)

| Lámina | Tiempo | Qué decir |
|---|---|---|
| 1 · Portada | 0:00–0:15 | “CRM Inteligente centraliza WhatsApp, Gmail y web, clasifica con JEV, automatiza con agentes y deriva a humanos cuando hace falta. Es un sistema funcional con base de datos, colas, canales reales y pruebas.” |
| 2 · Problema / Outcome | 0:15–0:45 | “Problema: canales fragmentados, trabajo manual y datos sin aprovechar. Outcome: historial único por cliente, automatización con agentes, colaboración IA–humano y dashboards con 8 KPIs. Validado con identidad entre canales, SLA y 40 casos etiquetados.” |
| 3 · Arquitectura | 0:45–1:20 | “Cuatro capas: FastAPI + WebSockets + canales; JEV, orquestador, 3 tipos de agentes con 10 herramientas y RAG; PostgreSQL 17 con pgvector y Redis. El dashboard consume la API, no la base; la respuesta humana vuelve al canal del cliente; hay auth por roles y auditoría.” |
| 4 · JEV y agentes | 1:20–2:00 | “JEV devuelve intención, categoría, prioridad, confianza, agente y probabilidad de escalar. El orquestador elige agente o humano; `no_consulta` (spam/avisos) no se responde. 6 herramientas sobre el CRM y 4 externas simuladas. Evaluación: 40 casos, accuracy 0.85, Macro F1 0.902 y recall de escalado 1.0. La suite automatizada tiene 120 pruebas pasando y 7 opt-in omitidas (127 en total). En ejecución usamos opencode; Clef-Flash 9B local está implementado y evaluado como opción.” |
| 5 · IA Development Log | 2:00–2:30 | “18 hitos en 8 días: humano define alcance, OAuth, QR y merge commits; agentes implementan código, docs y PPTX con ramas, commits convencionales y registro auditable en AI_DEVELOPMENT_LOG, CHANGELOG y SPECS.” |
| 6 · Números de entrega | 2:30–3:00 | “Al cierre: 7/7 issues cerrados (2 humano, 5 agente), 71 commits identificables (17 merge commits de PR humano + 54 agentes), 17/17 PRs mergeados y CI verde. Paso a la demo en vivo.” |


---

## Bloque 2 — Demo en vivo (3:00–5:00)

### 3:00–3:20 · Dashboard (20 s)

“El dashboard consume `/api/analytics/summary`; aquí están los 8 KPIs y los 5 gráficos: volumen por canal, intenciones, resueltos por IA, escalados, tiempos de respuesta y CSAT.”

### 3:20–3:40 · Bandeja (20 s)

“Esta es la cola priorizada: primero lo que ya incumplió el SLA. Cada escalado tiene prioridad, vencimiento, responsable y deja un aviso en la campanita.”

### 3:40–4:25 · WhatsApp en vivo (45 s)

Desde el teléfono **63140303** envía al **63140302**:

> “Hola, ¿cuál es el horario de atención?”

Llega la respuesta en segundos. Di:

“Entró por WhatsApp, el puente Baileys lo reenvió al CRM, JEV lo clasificó y el agente respondió.”

Luego cambia a la conversación en la bandeja unos segundos para mostrar el historial guardado.

### 4:25–4:50 · Identidad o Gmail (25 s)

Elige una:

- **Contactos (recomendado):** muestra un contacto con canales web, WhatsApp y correo unidos; “el mismo cliente se consolidó usando identificadores y detalles, y la decisión quedó auditada”.
- **Gmail:** si ya tienes el hilo abierto, muestra la conversación respondida; “un correo real llegó por Pub/Sub y se respondió en el mismo hilo”. No envíes un correo en vivo para no gastar tiempo.

### 4:50–5:00 · Cierre (10 s)

“En resumen: reduce trabajo repetitivo, no pierde contexto y deja al humano donde aporta. Hay 40 casos evaluados, recall de escalado 1.0, 120 pruebas pasando y 7 opt-in omitidas y documentación completa en el repositorio. Gracias.”

---

## Si algo falla durante la demo

- **WhatsApp tarda:** muestra la conversación ya respondida en la bandeja y sigue con la siguiente sección.
- **No carga la app:** vuelve a la lámina 6 y di “quedó verificado en ejecución; el detalle está en `docs/`”.
- **No hacer:** tocar terminales, logs o reiniciar servicios delante del jurado.
- **Gmail en vivo:** no es necesario; ya fue verificado. Si preguntan, responde en Q&A.

## Preguntas frecuentes — respuestas cortas

- **¿Por qué opencode y no Clef?** JEV tiene motor seleccionable por `JEV_ENGINE`, independiente de `AGENT_ENGINE`. Clef-Flash 9B local está implementado y evaluado con GPU; opencode es el motor activo para no consumir GPU/batería.
- **¿Qué está simulado?** Las herramientas externas: ERP, envíos, pagos y CRM externo. El resto — base de datos, Redis, JEV, agentes, canales y autenticación — es real.
- **¿Qué pasa si falla el modelo?** Cae a un respaldo heurístico marcado `fallback_heuristico`; nunca se presenta como JEV.
- **¿Seguridad?** Roles admin/agente/supervisor, pedido consultado solo si pertenece al contacto de la conversación, validación de email, deduplicación por `external_id`, filtros anti-bucle en Gmail/WhatsApp y auditoría en `action_logs`.
- **¿Identidad entre canales?** Coincidencia por identificador exacto (correo/teléfono/WhatsApp), teléfono normalizado o nombre normalizado único sin conflictos; se audita la confianza y los detalles.
- **¿Métricas de JEV?** 40 casos: accuracy 0.85, Macro F1 0.902, recall de escalado 1.0, ~0.78 s por decisión en GPU.
- **¿Qué falta?** Firma `X-Hub-Signature-256` de Meta y validación OIDC de Pub/Sub, migraciones con Alembic, multi-tenant, rate limiting/paginación e integraciones reales.

## Precisión sobre las láminas

El PPTX menciona “Clef-Flash 9B local”, “120 passed · 7 skipped (127 total)” y los números de cierre (7 issues, 71 commits, 17 PRs). Para no contradecirte, dilo oralmente así: **“en ejecución corre opencode; Clef local está implementado y evaluado como opción; la suite tiene 120 pruebas pasando y 7 opt-in omitidas (127 en total); el repositorio está integrado en `main`.”**
