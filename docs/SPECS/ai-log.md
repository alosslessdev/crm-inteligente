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
