# Historial de cambios

Registro de hitos del repositorio (detalle completo: `git log --oneline --decorate`).

| Commit | Hito | Autor |
| --- | --- | --- |
| b9b612c | CRM base: FastAPI, agentes, RAG, UI y pruebas | agente |
| c3ccd46 | Docker, CI y LICENSE | agente |
| 1f047ca | JEV con opencode, herramientas y canales | agente |
| 38d5cb2 | pgvector y Redis (colas y eventos) | agente |
| 729cc39 | Embeddings reales, evaluación y canales verificados | agente |
| d8cff48 | Cliente Jev/SystemOne (Clef) | agente |
| 8a74ad9 | Compatibilidad con servidor Clef real | agente |
| 7fef878 | Clef local con GPU y calibración | agente |
| 00791a6 | RAG tolerante y reparto de VRAM | agente |
| e564dd8 | Documentación de servicio Clef | agente |
| 0489d40 | Diagrama Mermaid | agente |
| f40e40f | Diagrama alineado con el original | agente |
| 456daf4 | Correcciones visibles en el diagrama | agente |
| b14ba02 | Gmail: OAuth con refresh automático y scripts de setup/Pull | agente |
| ee76b4c | Gmail: ignorar mensajes propios etiquetados `SENT` | agente |
| 1ba3543 | Gmail: asuntos RFC 2047 y filtros anti-bucle | agente |
| d44a1c9 | Gmail/JEV: rebotes y correos automáticos; recorte de texto para Clef | agente |
| e098468 | Gmail: watch `INBOX,SPAM` y no responder a `no_consulta` | agente |
| bf8d5cf | WhatsApp Baileys: puente Node con QR (rama `feature/whatsapp-baileys`) | agente |
| 062a9e1 | WhatsApp: soporte Baileys restaurado en canales/config/health | agente |
| 465104c | WhatsApp: segunda sesión Baileys para simular al usuario | agente |
| ef7b57e | WhatsApp: recibir mensajes reales (presencia + resolución JID LID) | agente |
| 9ac3263 | WhatsApp: mensajes de prueba naturales identificados por id de WhatsApp | agente |
| b37eac5 | Identidad entre canales, herramientas externas simuladas y cola humana con SLA | agente |
| 2a3edf4 | Merge PR #10 (`feature/gmail-oauth`) | humano |
| ce7689d | Merge de `main` en `feature/whatsapp-baileys` | agente |
| c9a4951 | Merge PR #9 (`feature/whatsapp-baileys`) | humano |
| 9f4d382 | CI: compatibilidad Python 3.11 en `evaluate_jev.py` | agente |
| c418e44 | Merge PR #11 (`fix/ci-python311`) | humano |
| fd932ec | Specs, AI log y guía de entrega | humano |
| 171f8ef | Presentación de 5 láminas (HTML, PDF y guion) | humano |
| 63f1ecc | Ajuste de la presentación (SVG intermedio no usado) | humano |
| (PR #7) | Entrega actualizada: checklist, specs, AI log, diagrama y presentación con el estado final | humano + agente |
| 6aec88d | JEV: `complete(..., engine=...)` respeta `JEV_ENGINE` aunque los agentes usen `AGENT_ENGINE=openai` | agente |
| (PR #12) | Presentación editable `docs/PRESENTACION.pptx` (5 láminas A4) y documentación actualizada para el motor opencode | agente |
| (PR #13) | Túnel de Gmail con Pinggy por 443: supervisor con reconexión, actualización automática de Pub/Sub y correo real verificado en el hilo | agente |
| (PR #14) | Túnel principal con ngrok (`ngrok http 8000`): supervisor que valida health y actualiza solo `gmail-push-sub`; correo real verificado por ngrok | agente |



