# AI Development Log

Registro de desarrollo asistido por IA para la entrega del proyecto. Documento raíz; el detalle por especificación está en `docs/SPECS/ai-log.md`.

## Convención de autoría

- `humano`: cambios pedidos, decisiones y configuración hechos directamente por el estudiante
  (incluye la creación de la app OAuth en Google Cloud, autorización de la cuenta de Gmail y el
  escaneo de los QR de WhatsApp); los merge commits de PR los firma `alosslessdev`.
- `agente`: cambios producidos por asistentes/subagentes de IA y verificados por el estudiante;
  se identifican por la rama, el mensaje convencional del commit y su registro en este archivo,
  `CHANGELOG.md` y `docs/SPECS/ai-log.md`.

## Entradas

| Fecha | Tarea | Autor | Verificación |
| --- | --- | --- | --- |
| 2026-12-08 | Andamiaje inicial del CRM (API, agentes, RAG, UI, tests) | agente | pytest |
| 2026-12-09 | JEV con opencode y adaptadores de canal | agente | pytest + integración |
| 2026-12-10 | pgvector y colas Redis | agente | pytest + infra |
| 2026-12-11 | Embeddings reales, evaluación y Docker | agente | pytest + docker build |
| 2026-12-12 | Clef local con GPU y calibración | agente | pytest + evaluación JEV |
| 2026-12-13/14 | Diagrama arquitectura y documentación inicial | humano + agente | parser Mermaid |
| 2026-12-15 | Gmail OAuth con refresh automático, scripts de setup y modo Pull | agente | pytest + envío real Gmail API |
| 2026-12-15 | Gmail real: `users.watch` INBOX/SPAM, Pub/Sub Push/Suscripción, túnel HTTPS | humano (OAuth en Console y consentimiento) + agente | correo real recibido y respuesta en el mismo hilo |
| 2026-12-15 | Protección de Gmail contra bucles/rebotes, RFC 2047, no respuesta a `no_consulta` | agente | pytest (83 → 86) + prueba real en Spam |
| 2026-12-15 | WhatsApp Baileys: puente con QR, presencia, resolución JID LID, dos sesiones | humano (escaneo QR de 63140302 y 63140303) + agente | E2E real usuario→CRM→respuesta, `pytest` |
| 2026-12-16 | Identidad del cliente entre canales (`app/identity.py`) | agente | `tests/test_identity.py`, prueba en caliente web→WhatsApp |
| 2026-12-16 | Herramientas externas simuladas y sincronización del agente de ventas | agente | `tests/test_agents_mock.py` |
| 2026-12-16 | Prioridad, SLA, cola priorizada y avisos para el equipo humano | agente + subagente UI | `tests/test_tickets_sla.py`, `tests/test_api_escalado.py`, UI en navegador |
| 2026-12-16 | Empaquetado de entrega (specs, AI log, diagrama, presentación) y merge de PRs | humano + agente | `pytest` 116 passed / 7 skipped, problemas cerrados, CI 3.11 |
| 2026-12-16 | Presentación editable en PPTX (5 láminas A4, diagrama nativo y notas del orador) | agente + subagente PPTX | generación con `python-pptx`, conversión LibreOffice y revisión visual de las 5 láminas |
| 2026-12-16 | JEV en ejecución pasa a `opencode` sin Clef local: enrutado por `JEV_ENGINE` independiente de `AGENT_ENGINE` | agente + subagente de motor | `pytest` 117 passed / 7 skipped; 4 mensajes reales por cola con `source=opencode`; `/api/health`; `clef-server` detenido |
| 2026-12-16 | Túnel Gmail reparado con Pinggy por puerto 443; supervisor reconecta y actualiza Pub/Sub | agente | correo real ppaann→timesearchinquiries clasificado con opencode (consulta_general, 0.96) y respondido en el mismo hilo; reconexión forzada verificada |
| 2026-12-16 | Túnel principal migrado a ngrok con supervisor (health + actualización automática de Pub/Sub) | agente | correo real por ngrok clasificado (consulta_general, 0.93) y respondido en el mismo hilo; health HTTP 200 por URL pública |


## Verificación final (2026-12-16)

- `python3 -m pytest -q` en `main`: **116 passed, 7 skipped**.
- Integración con infraestructura real: `CRM_INFRA=1 … pytest tests/test_infra.py tests/test_whatsapp_e2e.py`
  (PostgreSQL + Redis + dos sesiones Baileys).
- Gmail real (`timesearchinquiries@gmail.com`): consulta respondida en el mismo hilo; rebote
  ignorado; watch `INBOX,SPAM` renovado por timer diario.
- WhatsApp real: sesión del CRM `50763140302`, sesión del usuario `50763140303`; E2E superado
  sin marcas en el texto del cliente.
- CI de GitHub Actions en Python 3.11 y 3.12 (PR #11 corrige la compatibilidad del CLI de
  evaluación).
- UI verificada en navegador: login supervisor, campanita de avisos y cola priorizada (SLA) con
  cuenta atrás.

## Actualización (2026-12-16) — JEV con opencode y presentación PPTX

- **JEV**: `app/llm_provider.py::complete` y `complete_json` aceptan `engine` explícito;
  `app/jev.py::classify` pasa `engine=settings.jev_engine`. Así el clasificador usa
  `JEV_ENGINE=opencode` aunque los agentes sigan con `AGENT_ENGINE=openai` (Ollama). Test de
  regresión: `test_jev_uses_jev_engine_even_if_agents_use_another`.
- **Despliegue**: `crm-server` y `crm-worker` reiniciados con `JEV_ENGINE=opencode`,
  `JEV_MODEL=opencode/deepseek-v4.1-flash-free`, `OPENCODE_BIN=/home/asdf/.opencode/bin/opencode`;
  `clef-server` detenido para no consumir GPU/batería (reactivable si se necesita).
- **Verificación en caliente**: `/api/health` → `jev.motor=opencode`, `jev.disponible=true`; 4
  mensajes reales por `POST /api/channels/web/webhook` + cola Redis (pedido, queja, spam y
  cotización) con `source=opencode`, sin `fallback_heuristico` ni llamadas a `:8081`.
- **Presentación**: `docs/PRESENTACION.pptx` (5 láminas A4 horizontal, editable, notas del orador
  y diagrama vectorial) generada con `python-pptx`; verificada con LibreOffice; enlazada en
  `docs/PRESENTACION.md` y `ENTREGA.md`.
- **Suite**: `python3 -m pytest -q` → **117 passed, 7 skipped** (incluye el test de enrutado).

