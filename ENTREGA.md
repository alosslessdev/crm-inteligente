# Guía de entrega

## Repositorio

- URL: https://github.com/alosslessdev/crm-inteligente
- Rama principal: `main` — todos los PRs integrados con merge commit (historial de integración visible).
- Ramas de trabajo usadas (se conservan como evidencia):

| Rama | PR | Contenido |
| --- | --- | --- |
| `feature/gmail-oauth` | #10 | Gmail OAuth + watch INBOX/SPAM, WhatsApp Baileys operativo, identidad entre canales, herramientas simuladas, SLA y cola humana |
| `feature/whatsapp-baileys` | #9 | Puente Baileys (QR local), reconciliado con `main` en `ce7689d` |
| `fix/ci-python311` | #11 | Compatibilidad Python 3.11 del CLI de evaluación |
| `entrega/documentacion` | #7 | Guía de entrega, specs, AI log, CHANGELOG, presentación |
| `feature/opencode-jev-pptx` | #12 | JEV con motor opencode independiente de `AGENT_ENGINE`, presentación editable PPTX y documentación actualizada |
| `fix/tunnel-pinggy` | #13 | Túnel Gmail con Pinggy (puerto 443), supervisor con reconexión y actualización automática de Pub/Sub; correo real verificado |
| `fix/tunnel-ngrok` | #14 | Túnel principal de Gmail con ngrok y supervisor que actualiza automáticamente el endpoint Push; correo real verificado |

## Entregables

| Entregable | Evidencia | Estado |
| --- | --- | --- |
| Repositorio Git con uso de branch | `git branch -a`; ramas de la tabla anterior; merge commits de cada PR | ✅ |
| Issues | GitHub Issues #1–#6 y #8 (todos cerrados; tabla siguiente) | ✅ |
| Commits identificables (humano / Agente) | Merge commits de PRs por `alosslessdev` (humano); commits de desarrollo con mensajes convencionales (`feat:`, `fix:`, `test:`, `docs:`) y autoría registrada en `CHANGELOG.md`, `AI_DEVELOPMENT_LOG.md` y `docs/SPECS/ai-log.md` | ✅ |
| PRs / Equivalente | PRs #7, #9, #10, #11, #12, #13 y #14 integrados en `main` | ✅ |
| Pruebas automatizadas | `tests/` (pytest), CI GitHub Actions (Python 3.11 y 3.12), `scripts/evaluate_jev.py`, `scripts/check_channels.py --dry-run`, `scripts/gmail_pull_bridge.py`, `scripts/check_whatsapp_e2e.py` y `tests/test_infra.py` contra PostgreSQL/Redis reales | ✅ |
| Historial de cambios | `CHANGELOG.md` + `git log --oneline --decorate` | ✅ |
| Pruebas unitarias | `python3 -m pytest -q` → **117 passed, 7 skipped** (los 7 omitidos son integración/infra opt-in con `CRM_INFRA=1` o `JEV_INTEGRATION=1`) | ✅ |
| Modelo de datos | `app/db.py` + `app/migrations.py` + `docs/SPECS/data-model.md` | ✅ |
| Diagrama de arquitectura final | `docs/ARQUITECTURA.mmd` + `docs/ARQUITECTURA.md` | ✅ |
| README | `README.md` | ✅ |
| AI Development Log | `AI_DEVELOPMENT_LOG.md` + `docs/SPECS/ai-log.md` | ✅ |
| Specs | `docs/SPECS/`: `outcome.md`, `architecture.md`, `business-rules.md`, `api.md`, `acceptance-criteria.md`, `ai-log.md`, `data-model.md` | ✅ |
| Presentación (PPTX 6 láminas, 16:9; PDF/HTML 5 láminas) | `docs/PRESENTACION.pptx`, `docs/PRESENTACION.pdf`, `docs/presentacion.html`, `docs/PRESENTACION.md` | ✅ |

## Issues y PRs

### Issues (todos cerrados)

| Issue | Título | Autor | Estado |
| --- | --- | --- | --- |
| #1 | Entrega: repositorio, ramas y autoría | humano | cerrado |
| #2 | Implementar CRM base con agentes y RAG | agente | cerrado |
| #3 | Integrar JEV con proveedor de inferencia | agente | cerrado |
| #4 | Persistencia vectorial con pgvector y colas Redis | agente | cerrado |
| #5 | Servir Clef-Flash 9B local como clasificador | agente | cerrado |
| #6 | Documentación de arquitectura y specs finales | humano | cerrado |
| #8 | Soporte de WhatsApp con Baileys (QR) | agente | cerrado |

### Pull requests (todos mergeados)

| PR | Título | Autor | Estado |
| --- | --- | --- | --- |
| #7 | docs: especificaciones y guía de entrega (Issue #1, #6) | humano | mergeado |
| #9 | feat: WhatsApp con Baileys (puente QR local) | agente | mergeado |
| #10 | feat(email,whatsapp): OAuth Gmail + watch INBOX/SPAM y WhatsApp con Baileys | agente | mergeado |
| #11 | fix(ci): compatibilidad Python 3.11 en evaluate_jev | agente | mergeado |
| #12 | feat(jev): opencode como motor activo de JEV y presentación PPTX | agente | mergeado |
| #13 | fix(gmail): túnel Pinggy por puerto 443 con supervisor y verificación de correo real | agente | mergeado |
| #14 | fix(gmail): túnel ngrok con supervisor y endpoint Push actualizado automáticamente | agente | mergeado |



## Qué se implementó (resumen)

- **Canales reales**: chat web (WebSocket), Gmail (OAuth con refresh automático, `users.watch`
  `INBOX,SPAM`, Pub/Sub Push o Pull, respuesta en el mismo hilo, filtros contra bucles/rebotes),
  WhatsApp vía Baileys (puente Node con QR, sesión del CRM y segunda sesión para simular al
  usuario; resolución LID → teléfono) y Meta Cloud API.
- **JEV**: motor seleccionable por `JEV_ENGINE` e independiente de `AGENT_ENGINE`: `opencode`
  activo por defecto (`opencode/deepseek-v4.1-flash-free` vía CLI local, sin GPU), `clef`
  (Clef-Flash 9B local, API Jev/SystemOne, opcional), `openai` y respaldo heurístico;
  `tipo_solicitud=no_consulta` (no es consulta ni reclamo) no se responde.
- **Agentes**: 10 herramientas (6 sobre el CRM + 4 externas simuladas: ERP, envíos, pagos y
  CRM externo) con auditoría en `action_logs`.
- **Identidad del cliente entre canales**: `app/identity.py` une web, WhatsApp y correo en un
  solo contacto usando identificadores y detalles del cliente (nombre normalizado único y sin
  conflictos), con la decisión auditada.
- **Colaboración IA–humano**: tickets con prioridad, SLA (15 min / 4 h / 24 h), cola priorizada
  (`/api/tickets/queue`), avisos internos (`notifications` + campanita en la UI) y
  `/ws/staff`; el humano responde por el canal del cliente y cierra con CSAT.
- **Datos e infraestructura**: PostgreSQL 17 + pgvector (`vector(768)`), Redis (cola
  `crm:jobs`, pub/sub, worker), Clef-Flash 9B local opcional (`clef-server`, detenido por defecto
  para no gastar GPU/batería), Ollama para embeddings y agentes.
- **Calidad**: pytest + CI en 3.11/3.12, evaluación de JEV sobre 40 casos etiquetados, pruebas
  de contrato de canales, de infraestructura y E2E de WhatsApp.

## Comandos de verificación

```bash
# Suite completa (sin servicios externos)
python3 -m pytest -q                                   # 117 passed, 7 skipped

# Infraestructura real (PostgreSQL + Redis) y E2E de WhatsApp con dos sesiones Baileys
CRM_INFRA=1 DATABASE_URL=postgresql+psycopg://postgres:crm@localhost:5432/crm \
  REDIS_URL=redis://localhost:6379/0 \
  python3 -m pytest -q tests/test_infra.py tests/test_whatsapp_e2e.py

# Evaluación de JEV (40 casos etiquetados)
python3 scripts/evaluate_jev.py --engine opencode   # o --engine clef con Clef local

# Canales: peticiones de salida sin red y envío real con credenciales
python3 scripts/check_channels.py --dry-run
python3 scripts/check_channels.py

# E2E de WhatsApp real (usuario 63140303 → CRM 63140302 → respuesta)
DATABASE_URL=postgresql+psycopg://postgres:crm@localhost:5432/crm \
  python3 scripts/check_whatsapp_e2e.py --timeout 90
```

## Límites conocidos y próximos pasos

- Producción: rate limiting y paginación, migraciones con Alembic, multi-tenant, retención de
  datos personales y despliegue con HTTPS propio (el túnel gratuito es solo para la demo).
- Canales: el webhook de Meta Cloud API aún no valida `X-Hub-Signature-256`; Pub/Sub se verifica
  con token propio en lugar de OIDC.
- ERP, envíos, pagos y CRM externo son **simulados** (deterministas y marcados con su origen);
  sustituirlos por integraciones reales no cambia la interfaz de las herramientas.
- Evaluación: el conjunto etiquetado tiene 40 casos; ampliarlo mejora la estimación de métricas.

## Documentación relacionada

- [`README.md`](README.md) — arranque, configuración, API, pruebas.
- [`docs/ARQUITECTURA.md`](docs/ARQUITECTURA.md) y [`docs/ARQUITECTURA.mmd`](docs/ARQUITECTURA.mmd) — arquitectura final.
- [`docs/SPECS/`](docs/SPECS/) — especificaciones formales.
- [`docs/GMAIL_SETUP.md`](docs/GMAIL_SETUP.md) — Gmail OAuth, watch y Pub/Sub.
- [`docs/WHATSAPP_BAILEYS.md`](docs/WHATSAPP_BAILEYS.md) — puente Baileys y dos sesiones.
- [`docs/EVALUACION_JEV.md`](docs/EVALUACION_JEV.md) — evaluación del clasificador.
- [`AI_DEVELOPMENT_LOG.md`](AI_DEVELOPMENT_LOG.md) y [`CHANGELOG.md`](CHANGELOG.md).
