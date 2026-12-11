# CRM Inteligente

CRM de demostración para el proyecto semestral: centraliza mensajes de varios canales, **JEV**
clasifica cada mensaje con un modelo, los agentes ejecutan acciones con herramientas, los casos
que no puede resolver pasan a un humano y las métricas de atención se muestran en dashboards.

El motor por defecto es **opencode** (`opencode/deepseek-v4.1-flash-free`, sin credenciales).
También acepta cualquier API compatible con OpenAI (Ollama, vLLM…) y un modo sin modelo para
pruebas deterministas.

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

La ventana de **Chat del cliente** es pública: no requiere sesión. Los mensajes de canales
externos llegan por webhook y siguen el mismo pipeline.

## Flujo de un mensaje

```
canal (web / whatsapp / email / instagram)
  → adaptador del canal + deduplicación por external_id
  → JEV: intent, categoría, prioridad, tipo de solicitud, confianza, entidades, agente sugerido
  → orquestador:
       confianza baja, queja, cancelación, dato sensible, requiere autorización
         o petición de humano → ticket + bandeja humana
       resto → agente (ejecutor | soporte | ventas)
  → el agente elige una herramienta y la ejecuta:
       consultar_pedido · actualizar_contacto · crear_solicitud · consultar_solicitud
       consultar_base_conocimiento (RAG) · registrar_oportunidad
  → respuesta redactada y entregada por el canal (WebSocket en web)
  → auditoría de cada paso
```

Pruebas rápidas en el chat: `¿Cuánto cuesta el plan Pro?`, `¿Dónde está mi pedido PED-1042?`,
`¿Cuál es la política de devoluciones?`, `Quiero devolver el producto`, `Quiero hablar con un humano`.
Los casos escalados aparecen en **Bandeja humana**; al responder y resolver, el mensaje llega al
cliente por su canal y el ticket se cierra con CSAT.

## Endpoints principales

| Método | Ruta | Descripción |
|---|---|---|
| POST | `/api/auth/login` | Token firmado HMAC |
| POST | `/api/chat` | Mensaje del chat web; devuelve `ws_ticket` |
| GET/POST | `/api/channels/{channel}/webhook` | Verificación y mensajes de canales externos |
| GET | `/api/contacts`, `/api/contacts/{id}` | Directorio, historial, pedidos y solicitudes |
| GET | `/api/conversations/{id}?ticket=…` | Historial (token de usuario o de invitado) |
| GET/POST | `/api/tickets`, `/api/tickets/{id}/reply`, `/assign`, `/resolve` | Intervención humana |
| GET | `/api/analytics/summary` | KPIs y series para los gráficos |
| GET/POST | `/api/knowledge` | Documentos RAG (POST solo admin) |
| GET | `/api/audit` | Registro de decisiones, herramientas y envíos |
| GET | `/api/health` | Estado del motor JEV y canales disponibles |
| WS | `/ws?ticket=…` | Respuestas en tiempo real |

Documentación interactiva: <http://127.0.0.1:8000/docs>.

## Canales

| Canal | Entrada | Salida |
|---|---|---|
| `web` | `POST /api/chat` | WebSocket |
| `whatsapp` | Payload de WhatsApp Business Cloud API (o payload normalizado) | Graph API si hay `WHATSAPP_TOKEN` + `WHATSAPP_PHONE_ID` |
| `email` / `gmail` | Notificación Pub/Sub de Gmail (o payload normalizado) | Gmail API si hay `GMAIL_TOKEN` |
| otros | Payload normalizado `{"external_id","text","contact"}` | Sin envío; queda registrado |

`GET /api/channels/whatsapp/webhook` responde el `hub.challenge` de verificación. Sin
credenciales el CRM registra la conversación y marca el envío como omitido en la auditoría.

## Configuración

Copiar `.env.example` a `.env` y exportar las variables necesarias.

- `JEV_ENGINE`: `opencode` (por defecto), `openai` o `heuristico`.
- `JEV_MODEL`: modelo de opencode, por defecto `opencode/deepseek-v4.1-flash-free`.
- `JEV_TIMEOUT`: segundos por llamada al modelo (60 por defecto).
- `LLM_BASE_URL`, `LLM_API_KEY`, `LLM_MODEL`: motor alternativo compatible con OpenAI.
- `ESCALATION_CONFIDENCE` (0.62) y `RAG_MIN_SCORE` (0.16).
- `WHATSAPP_TOKEN`, `WHATSAPP_PHONE_ID`, `WHATSAPP_VERIFY_TOKEN`, `GMAIL_TOKEN`.
- `CHANNEL_WEBHOOK_TOKEN`: si se define, exige la cabecera `X-Webhook-Token`.
- `DATABASE_URL`: PostgreSQL en producción; la demo usa SQLite.

## Pruebas

```bash
python -m pytest -q                      # 17 pruebas, sin modelo (deterministas)
JEV_INTEGRATION=1 python -m pytest -q -k opencode   # JEV real con opencode
```

Cubren clasificación y normalización de JEV, selección de herramientas por el modelo, creación de
solicitudes, aislamiento de datos entre clientes, escalado y cierre con humano, idempotencia de
webhooks, adaptadores de WhatsApp y Gmail, analítica, permisos y RAG.

## Límites del MVP y ruta a producción

La demo persiste en SQLite, ejecuta los agentes en el mismo proceso, usa un recuperador TF-IDF
local y envía por los canales solo si hay credenciales. Para producción: PostgreSQL con
`pgvector`, colas Redis para agentes lentos, workers separados con pub/sub para los WebSockets y
credenciales reales de WhatsApp/Gmail. El detalle está en `docs/ARQUITECTURA.md`.
