# CRM Inteligente

CRM de demostración para el proyecto semestral: centraliza mensajes de varios canales, clasifica
intenciones con IA, ejecuta acciones mediante agentes, deriva casos a un humano y muestra métricas
de atención en dashboards. Funciona sin claves ni servicios externos; el clasificador local es
determinístico y se puede sustituir por cualquier API compatible con OpenAI (incluido Ollama).

## Inicio rápido

```bash
python -m pip install -r requirements.txt
python -m uvicorn app.main:app --reload
```

Abrir <http://127.0.0.1:8000>. La base SQLite se crea y se siembra sola en `data/crm.db`.

Usuarios demo (contraseña `demo1234`):

| Correo | Rol | Permisos |
|---|---|---|
| `admin@crm.demo` | admin | todo, incluido indexar documentos y crear usuarios |
| `agente@crm.demo` | agente | bandeja, respuestas, contactos, dashboard |
| `supervisor@crm.demo` | supervisor | igual que agente |

La ventana de **Chat del cliente** es pública: no requiere sesión. Los mensajes enviados desde
ahí o desde un webhook de canal siguen el mismo pipeline.

## Flujo de un mensaje

```
canal (web / whatsapp / email / instagram)
  → deduplicación por external_id
  → clasificador: intent, categoría, prioridad, confianza
  → orquestador:
       confianza baja, queja, cancelación, dato sensible o petición de humano → ticket + bandeja
       consulta_pedido / actualizar_contacto       → agente ejecutor
       cotización                                   → agente ventas
       resto                                        → agente soporte (RAG)
  → respuesta al cliente por REST + WebSocket
  → registro en auditoría
```

Pruebas rápidas en el chat: `¿Cuánto cuesta el plan Pro?`, `¿Dónde está mi pedido PED-1042?`,
`Actualizar mis datos, mi correo es nuevo@correo.com`, `Quiero hablar con un agente humano`.
Los casos escalados aparecen en **Bandeja humana**; al responder y resolver, el mensaje llega al
chat del cliente por WebSocket y el ticket se cierra con CSAT.

## Endpoints principales

| Método | Ruta | Descripción |
|---|---|---|
| POST | `/api/auth/login` | Token firmado HMAC |
| POST | `/api/chat` | Mensaje del chat web; devuelve `ws_ticket` |
| POST | `/api/channels/{channel}/webhook` | Mensaje de canal externo (idempotente) |
| GET | `/api/contacts`, `/api/contacts/{id}` | Directorio e historial unificado |
| GET | `/api/conversations/{id}?ticket=…` | Historial (token de usuario o de invitado) |
| GET/POST | `/api/tickets`, `/api/tickets/{id}/reply`, `/assign`, `/resolve` | Intervención humana |
| GET | `/api/analytics/summary` | KPIs y series para los gráficos |
| GET/POST | `/api/knowledge` | Documentos RAG (POST solo admin) |
| GET | `/api/audit` | Registro de decisiones y acciones |
| WS | `/ws?ticket=…` | Respuestas en tiempo real |

Documentación interactiva: <http://127.0.0.1:8000/docs>.

## Configuración

Copiar `.env.example` a `.env` y exportar las variables que se necesiten (o pasarlas al proceso).
Las relevantes:

- `LLM_BASE_URL` + `LLM_API_KEY` + `LLM_MODEL`: activan el clasificador LLM con salida JSON. Si
  la llamada falla, se usa el clasificador local sin interrumpir la atención.
- `ESCALATION_CONFIDENCE` (0.62): umbral por debajo del cual se deriva a un humano.
- `RAG_MIN_SCORE` (0.16): similitud mínima para usar un documento como respuesta.
- `CHANNEL_WEBHOOK_TOKEN`: si se define, exige la cabecera `X-Webhook-Token` en los webhooks.
- `DATABASE_URL`: permite pasar a PostgreSQL; la demo usa SQLite.

## Pruebas

```bash
python -m pytest -q
```

Usan una base SQLite temporal y cubren clasificación, agente de ventas, consulta de pedidos,
escalado + respuesta humana + cierre, idempotencia de webhooks, analítica, permisos y RAG.

## Límites del MVP y ruta a producción

La demo persiste todo en SQLite, ejecuta los agentes en el mismo proceso y usa un recuperador
TF-IDF local. Para producción: PostgreSQL con `pgvector`, colas Redis para agentes lentos,
adaptadores reales de WhatsApp/Gmail con verificación de webhooks, y despliegue de varios workers
con un bus pub/sub para los WebSockets. El detalle está en `docs/ARQUITECTURA.md`.
