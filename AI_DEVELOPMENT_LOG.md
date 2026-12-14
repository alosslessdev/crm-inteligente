# AI Development Log

Registro de desarrollo asistido por IA para la entrega del proyecto. Documento raíz; el detalle por especificación está en `docs/SPECS/ai-log.md`.

## Convención de autoría

- `humano`: cambios pedidos y revisados directamente por el estudiante.
- `agente`: cambios producidos por subagentes de IA (opencode-go, MiniMax M3.1 Flash) y verificados por el estudiante.
- Los commits incluyen el autor en el mensaje o se referencian en este archivo.

## Entradas

| Fecha | Tarea | Autor | Verificación |
| --- | --- | --- | --- |
| 2026-12-08 | Andamiaje inicial del CRM (API, agentes, RAG, UI, tests) | agente | pytest |
| 2026-12-09 | JEV con opencode y adaptadores de canal | agente | pytest + integración |
| 2026-12-10 | pgvector y colas Redis | agente | pytest + infra |
| 2026-12-11 | Embeddings reales, evaluación y Docker | agente | pytest + docker build |
| 2026-12-12 | Clef local con GPU y calibración | agente | pytest + evaluación JEV |
| 2026-12-13/14 | Diagrama arquitectura y documentación final | humano + agente | parser Mermaid |
