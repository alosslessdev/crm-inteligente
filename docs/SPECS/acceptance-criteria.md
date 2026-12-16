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

- Dado `JEV_ENGINE=opencode` y `AGENT_ENGINE=openai`, cuando JEV clasifica un mensaje, entonces la
  llamada al proveedor usa `engine="opencode"` y el resultado tiene `source="opencode"` (no usa el
  motor de los agentes). Cubierto por `test_jev_uses_jev_engine_even_if_agents_use_another`.
- En ejecución (2026-12-16): `/api/health` reporta `jev.motor=opencode` y
  `JEV_MODEL=opencode/deepseek-v4.1-flash-free`; 4 mensajes reales por webhook y cola Redis
  (pedido, queja, spam y cotización) se clasificaron con `source=opencode`, sin
  `fallback_heuristico` ni llamadas a `:8081`, con `clef-server` detenido.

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

## Identidad multi-canal

- Dado un contacto creado con correo, cuando llega un mensaje con el mismo correo, entonces se
  reutiliza el contacto. Cubierto por `test_mismo_correo_reutiliza_el_contacto`.
- Dado un contacto creado por web, cuando el mismo cliente escribe por WhatsApp (mismo número),
  entonces se reutiliza el contacto y se añade el canal `whatsapp`.
  Cubierto por `test_mismo_whatsapp_reutiliza_el_contacto_creado_por_web`.
- Dado un contacto con un nombre normalizado único y sin datos en conflicto, cuando llega un
  mensaje por otro canal con ese nombre, entonces se reutiliza por detalles del cliente.
  Cubierto por `test_detalles_del_cliente_unen_el_contacto_entre_canales`.
- Dado un cliente con nombre distinto, cuando llega un mensaje, entonces se crea un contacto
  nuevo. Cubierto por `test_nombre_distinto_crea_un_cliente_nuevo`.
- Dado un nombre compartido por varias fichas (ambiguo), cuando llega un mensaje, entonces no se
  fusiona y se crea una ficha nueva. Cubierto por `test_nombre_ambiguo_no_se_fusiona`.
- Dado un contacto con otro correo, cuando llega un mensaje con el mismo nombre, entonces el
  conflicto impide la fusión. Cubierto por `test_correo_distinto_impide_la_fusion`.
- Dado un teléfono con prefijo internacional frente al mismo número almacenado, cuando llega un
  mensaje, entonces se reconoce como el mismo contacto.
  Cubierto por `test_telefono_con_prefijo_distinto_es_el_mismo_contacto`.

## Mensajes que no son consulta ni reclamo

- Dado un mensaje con `tipo_solicitud=no_consulta` (spam/publicidad), cuando lo procesa el
  orquestador, entonces no se genera respuesta ni ticket y se registra como
  `no_consulta_sin_respuesta`. Cubierto por
  `test_spam_content_is_not_a_query_nor_complaint_and_gets_no_reply`.

## Herramientas externas simuladas

- Dada la herramienta `consultar_erp`, cuando se consulta un producto, entonces devuelve datos
  deterministas con origen `erp-simulado`; sin producto devuelve error.
  Cubierto por `test_consultar_erp_devuelve_datos_simulados_y_deterministas` y
  `test_consultar_erp_exige_producto`.
- Dada `consultar_envio`, cuando se consulta un seguimiento, entonces simula número, estado y
  ETA con origen `transportadora-simulada`. Cubierto por `test_consultar_envio_simula_el_seguimiento`.
- Dada `generar_pago`, cuando el monto es válido, entonces devuelve un enlace simulado; con
  monto inválido devuelve error. Cubierto por `test_generar_pago_devuelve_enlace_simulado` y
  `test_generar_pago_rechaza_monto_invalido`.
- Dado el agente de ventas, cuando registra una oportunidad, entonces la sincroniza con el
  pipeline externo simulado (`external_id`); la herramienta `sincronizar_crm_externo` reutiliza
  la oportunidad existente. Cubierto por
  `test_agente_de_ventas_sincroniza_con_el_pipeline_externo` y
  `test_sincronizar_crm_externo_reutiliza_la_oportunidad_existente`.
- Las herramientas simuladas están disponibles para los agentes que corresponden. Cubierto por
  `test_las_herramientas_simuladas_estan_disponibles_para_los_agentes`.

## Prioridad, SLA, cola y avisos

- Dada una intención crítica (`queja`, `dato_sensible`, `solicita_humano`), cuando se abre un
  ticket, entonces su prioridad es `alta`; las medias y bajas se derivan según la tabla.
  Cubierto por `test_prioridad_segun_intencion`.
- Dada una prioridad, cuando se abre el ticket, entonces `sla_due_at` suma 15/240/1440 minutos
  (configurables). Cubierto por `test_sla_calcula_vencimiento_segun_prioridad`.
- Dado un ticket cuyo vencimiento ya pasó, cuando se consulta su SLA, entonces
  `infringido=true`; si está a tiempo, `false`. Cubierto por
  `test_estado_sla_detecta_infringimiento`.
- Dados varios tickets, cuando se consulta la cola, entonces aparecen primero los que incumplen
  el SLA, luego por prioridad y vencimiento. Cubierto por
  `test_cola_prioriza_infringidos_y_prioridad`.
- Cuando el humano asigna o responde un ticket, entonces se fija `first_response_at` una sola
  vez. Cubierto por `test_primera_respuesta_marca_el_sla`.
- Al escalar un caso se deja un aviso para el rol `supervisor`. Cubierto por
  `test_aviso_para_el_equipo_humano`.
- Por API: el escalado avisa al equipo y aparece en `/api/tickets/queue`; un agente no ve los
  avisos del supervisor; la cola ordena por SLA infringido; tomar el caso registra la primera
  respuesta. Cubierto por `tests/test_api_escalado.py`
  (`test_escalado_avisa_al_equipo_y_aparece_en_la_cola`,
  `test_el_agente_no_ve_los_avisos_del_supervisor`,
  `test_la_cola_ordena_por_sla_infringido`, `test_tomar_el_caso_registra_la_primera_respuesta`).

## Gmail (OAuth, filtros y MIME)

- Dado `GMAIL_CLIENT_ID/SECRET/REFRESH_TOKEN`, cuando se construye el envío, entonces se renueva
  el access token y se cachea. Cubierto por `test_gmail_build_request_refreshes_and_caches_token`.
- Dado que el refresco falla, entonces se usa el `GMAIL_TOKEN` estático si existe. Cubierto por
  `test_gmail_refresh_failure_falls_back_to_static_token` y
  `test_gmail_static_token_without_refresh_config`.
- Dado un mensaje con etiqueta `SENT` o enviado por el propio buzón (o `+alias`), entonces no se
  procesa. Cubierto por `test_gmail_ignores_messages_sent_by_own_mailbox` y
  `test_gmail_ignores_messages_from_own_address_and_plus_alias`.
- Dado un asunto con acentos, cuando se responde, entonces se codifica en RFC 2047 y se decodifica
  al leer. Cubierto por `test_gmail_mime_encodes_non_ascii_subject_and_decodes_it`.
- Dado un mensaje en Spam, entonces solo se acepta si el watch incluye `SPAM`.
  Cubierto por `test_gmail_accepts_spam_only_when_watch_includes_spam`.
- Dados correos automáticos, de listas o rebotes, entonces se ignoran.
  Cubierto por `test_gmail_ignores_automated_and_bounce_messages`.

## WhatsApp (Baileys)

- Con `WHATSAPP_PROVIDER=baileys`, cuando se construye la petición de salida, entonces apunta a
  `{WHATSAPP_BRIDGE_URL}/send` con el número en dígitos; si hay token de puente, lo incluye; sin
  destinatario devuelve `None`. Cubierto por `test_baileys_build_request_targets_the_bridge`,
  `test_baileys_build_request_includes_bridge_token` y
  `test_baileys_without_recipient_returns_none`.
- Al enviar por Baileys, la petición se publica en el puente. Cubierto por
  `test_baileys_send_posts_to_bridge`.
- Un payload normalizado del puente se parsea como mensaje de WhatsApp. Cubierto por
  `test_baileys_inbound_normalized_payload_parses_as_whatsapp`.
- Integración real (opt-in `CRM_INFRA=1`): mensaje enviado por la sesión del usuario (63140303)
  → el CRM (63140302) registra la conversación, JEV clasifica, responde y el puente entrega la
  respuesta. Cubierto por `tests/test_whatsapp_e2e.py` y `scripts/check_whatsapp_e2e.py`.

## Integración continua

- La suite corre en GitHub Actions sobre Python 3.11 y 3.12; `scripts/evaluate_jev.py` evita
  sintaxis incompatible con 3.11 (PR #11). Estado: verde en `main`.
- Suite local (2026-12-16): `python3 -m pytest -q` → **117 passed, 7 skipped**, incluido el test
  de enrutado de JEV con `JEV_ENGINE` independiente de `AGENT_ENGINE`.

## Presentación editable

- `docs/PRESENTACION.pptx` contiene 5 láminas A4 horizontal equivalentes a
  `docs/presentacion.html` y `docs/PRESENTACION.pdf`, editables en PowerPoint/LibreOffice, con
  notas del orador y el diagrama de arquitectura en formas nativas. Verificado abriéndolo con
  `python-pptx` y renderizándolo con LibreOffice.

