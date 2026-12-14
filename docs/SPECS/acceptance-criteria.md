# Criterios de aceptación

Formato: **Dado** / **Cuando** / **Entonces**, con referencia a las pruebas que los cubren.

## Autenticación

- Dado un usuario demo con contraseña `demo1234`, cuando hace POST `/api/auth/login`, entonces
  recibe un token y los datos públicos del usuario. Cubierto por `test_login_and_health`.
- Dado credenciales inválidas, cuando hace login, entonces responde 401.

## Clasificación JEV

- Dado un mensaje de cliente, cuando JEV clasifica, entonces el resultado contiene intent,
  category, priority, tipo_solicitud, confidence, agente_sugerido, requiere_autorizacion,
  entidades y razon válidos. Cubierto por `test_jev_uses_model_output`, `test_jev_normalizes_invalid_model_output`.
- Dado que el modelo falla, cuando se clasifica, entonces cae al respaldo heurístico marcado como
  `fallback_heuristico`. Cubierto por `test_jev_falls_back_when_model_fails`.
- Dado un mensaje con datos sensibles, cuando se clasifica con el heurístico, entonces intent es
  `dato_sensible`, agente `humano`, confianza >= 0.9 y `requiere_autorizacion` verdadero.
  Cubierto por `test_heuristic_fallback_rules`.
- Dado un mensaje que pide humano, cuando se clasifica, entonces intent es `solicita_humano`
  y agente `humano`. Cubierto por `test_heuristic_fallback_rules`.

## Agentes y herramientas

- Dado un mensaje de cotización, cuando lo atiende el agente de ventas, entonces registra una
  oportunidad. Cubierto por `test_sales_agent_registers_opportunity`.
- Dado un código de pedido del propio cliente, cuando el ejecutor consulta, entonces devuelve
  estado y total. Cubierto por `test_executor_consults_order`.
- Dado que el modelo elige la herramienta, cuando se ejecuta, entonces se usa la herramienta
  elegida y se audita. Cubierto por `test_agent_selects_tool_with_model`.
- Dado un mensaje de devolución, cuando el agente crea la solicitud, entonces se crea una
  `Solicitud` con folio. Cubierto por `test_agent_creates_request`.
- Dado un pedido de otro contacto, cuando el ejecutor intenta consultarlo, entonces recibe
  `pedido_no_encontrado_o_no_pertenece`. Cubierto por `test_agent_cannot_read_another_contact_order`.

## Intervención humana

- Dado un caso escalado, cuando un agente responde y resuelve, entonces el ticket pasa a
  `resuelto`, la conversación a `cerrada` y el mensaje llega al cliente por su canal.
  Cubierto por `test_human_handoff_closes_the_loop`.

## Idempotencia

- Dado un mensaje con `external_id` repetido, cuando se reenvía por webhook, entonces el
  segundo se descarta como duplicado. Cubierto por `test_generic_webhook_is_idempotent`.

## Canales

- Dado un payload de WhatsApp, cuando se verifica y procesa, entonces responde el challenge y
  crea el mensaje. Cubierto por `test_whatsapp_verification_and_payload`.
- Dado una notificación Pub/Sub de Gmail, cuando se procesa, entonces se decodifica y parsea.
  Cubierto por `test_gmail_adapter_parses_notifications`.
- Dado un payload normalizado, cuando se procesa por el canal genérico, entonces funciona.
  Cubierto por `test_channel_contracts` (varios).

## Contactos y permisos

- Dado un usuario autenticado, cuando consulta contactos, entonces recibe el directorio.
- Dado un usuario sin rol admin, cuando intenta crear usuario o documento de conocimiento,
  entonces recibe 403. Cubierto por `test_analytics_and_permissions`.
- Dado un usuario autenticado, cuando consulta analítica, entonces recibe KPIs y series.
  Cubierto por `test_analytics_and_permissions`.

## Base de conocimiento

- Dado una consulta, cuando se recupera, entonces usa la base de conocimiento indexada.
  Cubierto por `test_retrieval_uses_knowledge_base`.
- Dado documentos indexados, cuando se consultan embeddings, entonces tienen vector.
  Cubierto por `test_knowledge_documents_are_indexed_with_vectors`.

## Embeddings

- Dado el backend hash, cuando se generan embeddings, entonces son deterministas y normalizados.
  Cubierto por `test_hash_backend_is_deterministic_and_normalized`.
- Dado un modelo real, cuando se sondea, entonces se obtiene la dimensión.
  Cubierto por `test_probe_dimension_uses_the_model`.

## Evaluación

- Dado el dataset, cuando se evalúa, entonces calcula precisión, recall, F1 y matriz.
  Cubierto por `test_evaluate_calcula_precision_recall_f1_y_matriz_exactas`.
- Dado el dataset real, cuando se evalúa con el heurístico, entonces completa sin error.
  Cubierto por `test_barrido_sobre_el_dataset_real_con_motor_heuristico`.

## Infraestructura

- Dado PostgreSQL con pgvector, cuando se inicializa, entonces la columna es `vector` y el
  índice ivfflat existe. Cubierto por `tests/test_infra.py`.
- Dado Redis, cuando se encola un trabajo, entonces el worker lo procesa y publica la respuesta.
  Cubierto por `tests/test_infra.py`.
- Dado un fallo del worker, cuando se reintenta, entonces se reintenta hasta
  `WORKER_MAX_ATTEMPTS`. Cubierto por `tests/test_infra.py`.
