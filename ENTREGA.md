# Guía de entrega

## Repositorio

- URL: https://github.com/alosslessdev/crm-inteligente
- Rama principal: `main`. Trabajo adicional en ramas y PRs cuando aplica.
- Autoría distinguida: `humano` frente a `agente` en commits y en `AI_DEVELOPMENT_LOG.md`.

## Entregables

| Entregable | Dónde |
| --- | --- |
| Repositorio Git con branches | `git branch -a` |
| Issues y PRs | GitHub del repositorio |
| Commits identificables | `git log` + `AI_DEVELOPMENT_LOG.md` |
| Pruebas automatizadas | `tests/` y `.github/workflows/ci.yml` |
| Pruebas unitarias | `python3 -m pytest -q` |
| Modelo de datos | `app/db.py` y `docs/SPECS/data-model.md` |
| Diagrama de arquitectura final | `docs/ARQUITECTURA.mmd` |
| README | `README.md` |
| AI Development Log | `AI_DEVELOPMENT_LOG.md` y `docs/SPECS/ai-log.md` |
| Especificaciones | `docs/SPECS/` |
| Historial de cambios | `CHANGELOG.md` y `git log` |
| Presentación (5 láminas) | `docs/PRESENTACION.pdf`, `docs/presentacion.html`, `docs/PRESENTACION.md` |

## Comandos de verificación

```bash
python3 -m pytest -q
python3 scripts/evaluate_jev.py --engine clef
python3 scripts/check_channels.py --dry-run
```

## Issues y PRs

| Issue/PR | Título | Autor | Estado |
| --- | --- | --- | --- |
| #1 | Entrega: repositorio, ramas y autoría | humano | abierto |
| #2 | Implementar CRM base con agentes y RAG | agente | abierto |
| #3 | Integrar JEV con proveedor de inferencia | agente | abierto |
| #4 | Persistencia vectorial con pgvector y colas Redis | agente | abierto |
| #5 | Servir Clef-Flash 9B local como clasificador | agente | abierto |
| #6 | Documentación de arquitectura y specs finales | humano | abierto |

Los PRs se crean al finalizar cada rama de trabajo; el historial queda en `git log`.
