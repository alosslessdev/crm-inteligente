# Registro de desarrollo con IA

Plantilla para registrar el trabajo realizado con asistencia de IA durante el desarrollo del CRM.
Cada entrada debe indicar modelo, tarea delegada, resultado y verificación.

## Plantilla de entrada

```
### Fecha
- Modelo: <nombre del modelo>
- Tarea delegada: <descripción breve>
- Archivos tocados: <lista>
- Resultado: <qué se obtuvo>
- Verificación: <pruebas o comprobaciones ejecutadas>
- Notas: <limitaciones o decisiones>
```

## Entradas iniciales

### 2026-12-14 — Clasificación JEV con modelo de decisiones
- Modelo: Cloudflare Clef-Flash (9B) servido en local vía llama.cpp (API Jev/SystemOne).
- Tarea delegada: clasificar mensajes entrantes con preguntas tipadas (intención, categoría,
  tipo de solicitud, agente, prioridad, probabilidad de escalado).
- Archivos tocados: `app/jev.py`, `app/jev_client.py`, `app/config.py`.
- Resultado: clasificación estructurada con confianza y probabilidad de escalado; entidades
  extraídas por el CRM del texto.
- Verificación: evaluación sobre 40 mensajes etiquetados (accuracy 0.8500, Macro F1 0.9020,
  recall de escalado 1.0). Ver `docs/EVALUACION_JEV.md` y `reports/jev_evaluation.md`.
- Notas: en CPU una decisión tarda 34-43 s; con GPU (28 capas) 1.0-2.1 s.

### 2026-12-14 — Clasificación JEV con modelo generativo
- Modelo: opencode (`opencode/deepseek-v4.1-flash-free`) y cualquier API compatible con OpenAI.
- Tarea delegada: clasificar mensajes con salida JSON y aplicar política de escalado.
- Archivos tocados: `app/jev.py`, `app/llm_provider.py`.
- Resultado: clasificación con motor seleccionable por `JEV_ENGINE`.
- Verificación: pruebas `test_jev_uses_model_output`, `test_jev_normalizes_invalid_model_output`,
  `test_jev_falls_back_when_model_fails`.
- Notas: ante fallo del modelo se usa el respaldo heurístico marcado como `fallback_heuristico`.

### 2026-12-14 — Agentes ejecutores
- Modelo: Ollama (`qwen3:4b` u otro modelo generativo configurado) vía API compatible OpenAI.
- Tarea delegada: elegir herramienta y redactar respuesta a partir de la clasificación.
- Archivos tocados: `app/agents.py`, `app/orchestrator.py`.
- Resultado: selección y ejecución de herramientas con auditoría de cada paso.
- Verificación: pruebas `test_agent_selects_tool_with_model`, `test_agent_creates_request`,
  `test_executor_consults_order`, `test_sales_agent_registers_opportunity`.
- Notas: los agentes requieren modelo generativo; no sirve un modelo de decisiones.

### 2026-12-14 — Embeddings y base vectorial
- Modelo: Ollama (`nomic-embed-text`) o API compatible OpenAI; respaldo determinista con hashing.
- Tarea delegada: generar embeddings para la base de conocimiento y búsqueda por similitud.
- Archivos tocados: `app/embeddings.py`, `app/rag.py`, `app/db.py`, `app/bootstrap.py`.
- Resultado: columna `vector(N)` en PostgreSQL (o JSON en SQLite) con alineación automática de
  dimensión al arrancar.
- Verificación: pruebas `test_hash_backend_is_deterministic_and_normalized`,
  `test_knowledge_documents_are_indexed_with_vectors`, `tests/test_infra.py`.

### 2026-12-14 — Orquestación del desarrollo
- Modelo: opencode-go (asistente de desarrollo) para coordinación y generación de código.
- Tarea delegada: especificación formal, refactorizaciones y generación de documentos.
- Archivos tocados: `docs/SPECS/*`.
- Resultado: documentos de especificación formal de la entrega.
- Verificación: revisión manual de coherencia con `app/main.py`, `app/db.py`, `app/jev.py`,
  `app/orchestrator.py`, `README.md` y `docs/ARQUITECTURA.md`.

### 2026-12-14 — MiniMax M3.1 Flash
- Modelo: MiniMax M3.1 Flash.
- Tarea delegada: generación y revisión de documentación y código auxiliar.
- Archivos tocados: `docs/SPECS/*`.
- Resultado: documentación de especificación alineada con el código.
- Verificación: enlaces internos y ausencia de marcadores pendientes.
- Notas: modelo usado como apoyo al desarrollo; no forma parte del runtime del CRM.

### 2026-12-15 — Gmail OAuth, watch INBOX/SPAM y filtros anti-bucle
- Modelo: asistente de desarrollo (opencode-go / deepseek-v4.1-flash) + configuración humana
  en Google Cloud Console y consentimiento OAuth en el navegador.
- Tarea delegada: refresco automático del access token (`gmail_access_token`), scripts
  `gmail_oauth_setup.py` (Desktop + `users.watch`) y `gmail_pull_bridge.py` (Pull), watch
  `INBOX,SPAM` con timer diario, filtros contra bucles/rebotes/listas/+alias y MIME RFC 2047;
  `tipo_solicitud=no_consulta` sin respuesta ni escalado.
- Archivos tocados: `app/channels.py`, `app/config.py`, `app/jev_client.py`,
  `app/orchestrator.py`, `scripts/gmail_oauth_setup.py`, `scripts/gmail_pull_bridge.py`,
  `docs/GMAIL_SETUP.md`, `tests/test_gmail_refresh.py`, `tests/test_jev_client.py`.
- Resultado: correo real recibido por Pub/Sub Push, clasificado con Clef, respondido en el mismo
  hilo; rebotes ignorados; spam publicitario sin respuesta y consulta legítima en Spam sí
  respondida.
- Verificación: `pytest` (83→86 passed, 6 skipped en la rama), pruebas reales con
  `timesearchinquiries@gmail.com`, 5 pruebas de refresco/MIME/filtros.
- Notas: el túnel HTTPS es solo para la demo (alternativa Pull sin túnel documentada); la
  creación del cliente OAuth Desktop es manual (no disponible por `gcloud`).

### 2026-12-15 — WhatsApp Baileys con dos sesiones
- Modelo: asistente de desarrollo + subagente de infraestructura (`TunnelFixer`) + escaneo de QR
  humano en dos teléfonos.
- Tarea delegada: puente Node `whatsapp-bridge/` (Baileys 7, QR local, `/health`, `/qr.png`,
  `/send`), presencia disponible y sincronización de historial (causa de que no llegaran
  `messages.upsert`), resolución de JID LID → teléfono, dos sesiones (CRM 63140302 y usuario
  63140303) con `BRIDGE_FORWARD=0` / `BRIDGE_IGNORE_FROM` para evitar realimentación, y script
  E2E con mensajes naturales identificados por `provider_message_id`.
- Archivos tocados: `whatsapp-bridge/index.js`, `app/channels.py`, `app/config.py`,
  `app/main.py`, `scripts/check_whatsapp_e2e.py`, `tests/test_whatsapp_baileys.py`,
  `tests/test_whatsapp_e2e.py`, `docs/WHATSAPP_BAILEYS.md`.
- Resultado: ciclo real usuario→CRM→JEV→respuesta por Baileys sin bucles; mensajes de prueba
  naturales (sin marca `e2e` en el texto).
- Verificación: `CRM_INFRA=1 pytest tests/test_whatsapp_e2e.py` (1 passed), E2E con tarjeta
  `[OK]` en 9 pasos, suites pasando en `main`.
- Notas: Baileys no usa la app de Meta; una sesión = un número. El 502 del túnel era
  `crm-server` caído, no un problema de facturación.

### 2026-12-16 — Identidad entre canales, sistemas simulados y cola humana con SLA
- Modelo: asistente de desarrollo + subagente de interfaz (UI) para la campanita y la cola SLA.
- Tarea delegada:
  - `app/identity.py`: consolidación del cliente por identificadores exactos, teléfono con otro
    formato y detalles del cliente (nombre normalizado único sin conflictos), con auditoría en
    `contacts.identity_confidence`/`identity_details`.
  - `app/agents.py`: cuatro herramientas externas simuladas y deterministas (`consultar_erp`,
    `consultar_envio`, `generar_pago`, `sincronizar_crm_externo`) con origen declarado, y
    sincronización de oportunidades del agente de ventas.
  - `app/tickets.py`: prioridad, SLA por prioridad, cola priorizada, primera respuesta y avisos
    (`notifications`, `/ws/staff`).
  - `web/`: campanita de avisos con contador y bloque «Cola priorizada (SLA)».
- Archivos tocados: `app/identity.py`, `app/tickets.py`, `app/agents.py`,
  `app/orchestrator.py`, `app/main.py`, `app/db.py`, `app/migrations.py`, `app/config.py`,
  `web/app.js`, `web/index.html`, `web/styles.css`, `tests/test_identity.py`,
  `tests/test_agents_mock.py`, `tests/test_tickets_sla.py`, `tests/test_api_escalado.py`.
- Resultado: cliente web+WhatsApp consolidado en un solo contacto; caso escalado con prioridad
  `alta`, SLA y aviso al supervisor; UI verificada en navegador.
- Verificación: `pytest` **116 passed, 7 skipped** en `main`; prueba en caliente de identidad y
  escalado; captura de la bandeja con cola SLA y campanita.

### 2026-12-16 — Cierre de entrega (documentación, PRs y CI)
- Modelo: asistente de desarrollo + revisión humana.
- Tarea delegada: actualización de specs, AI log, changelog, diagrama final, presentación y guía
  de entrega; merge de PRs #9, #10 y #11; corrección de sintaxis Python 3.11 en
  `scripts/evaluate_jev.py`; cierre de issues.
- Archivos tocados: `ENTREGA.md`, `AI_DEVELOPMENT_LOG.md`, `CHANGELOG.md`, `docs/SPECS/*`,
  `docs/ARQUITECTURA.md`, `docs/ARQUITECTURA.mmd`, `docs/PRESENTACION.md`,
  `docs/presentacion.html`, `docs/PRESENTACION.pdf`, `scripts/evaluate_jev.py`.
- Resultado: `main` con todos los PRs integrados, CI verde y las siete issues cerradas.
- Verificación: `python3 -m pytest -q` → 116 passed, 7 skipped; CI Python 3.11/3.12; revisión
  de enlaces y del diagrama Mermaid.

### 2026-12-16 — JEV con opencode (sin Clef local) y presentación editable PPTX
- Modelo: asistente de desarrollo + dos subagentes en paralelo (motor JEV y generación PPTX).
- Tarea delegada:
  - `app/llm_provider.py` y `app/jev.py`: parámetro `engine` en `complete`/`complete_json` para
    que JEV use `JEV_ENGINE` sin depender de `AGENT_ENGINE`; test
    `test_jev_uses_jev_engine_even_if_agents_use_another`.
  - Runtime: `JEV_ENGINE=opencode`, `JEV_MODEL=opencode/deepseek-v4.1-flash-free`,
    `JEV_TIMEOUT=60`, `OPENCODE_BIN=/home/asdf/.opencode/bin/opencode`; agentes sin cambios
    (`AGENT_ENGINE=openai` con Ollama); `clef-server` detenido.
  - `docs/PRESENTACION.pptx`: generación editable con `python-pptx` a partir del HTML (5 láminas
    A4 horizontal, diagrama nativo y notas del orador); correcciones de texto del diagrama y
    flechas de doble sentido.
- Archivos tocados: `app/jev.py`, `app/llm_provider.py`, `tests/test_crm.py`,
  `tests/test_evaluation.py`, `docs/PRESENTACION.pptx`, `docs/PRESENTACION.md`, `ENTREGA.md`,
  `CHANGELOG.md`, `AI_DEVELOPMENT_LOG.md`, `docs/SPECS/*`, `README.md`, `docs/ARQUITECTURA.md`.
- Resultado: JEV clasifica con opencode (`source=opencode`); Clef local queda opcional y detenido;
  la presentación se entrega también en PPTX editable.
- Verificación: `python3 -m pytest -q` → **117 passed, 7 skipped**; 4 mensajes reales vía webhook
  y cola Redis (pedido, queja, spam, cotización) con `source=opencode`; `/api/health` reporta
  `jev.motor=opencode`; PPTX de 5 láminas convertido y revisado con LibreOffice.

### 2026-12-16 — Túnel de Gmail: Pinggy → ngrok (red móvil)
- Contexto: `localhost.run` dejó de responder por el puerto 22; el quick tunnel de Cloudflare
  (`trycloudflare.com`) no publicó DNS de forma fiable ni con datos móviles.
- Solución: `scripts/crm_tunnel_supervisor.sh` levanta `ngrok http 8000`, consulta la API local
  de ngrok, valida `/api/health`, actualiza `pushEndpoint` de `gmail-push-sub` y escribe la URL
  vigente en `/tmp/tunnel-current-url`. El supervisor de Pinggy queda como respaldo en
  `scripts/pinggy_tunnel_supervisor.sh`.
- Verificación: correo real `ppaanncchhoo507@gmail.com → timesearchinquiries@gmail.com`
  (“Consulta de horario”) entregado por Pub/Sub a la URL de ngrok → HTTP 200; JEV
  `consulta_general` 0.93 (`source=opencode`); respuesta en el mismo hilo (2 mensajes).
