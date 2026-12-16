# Gmail API + Cloud Pub/Sub (paso a paso)

Estado de la parte de infraestructura (hecha con `gcloud`, cuenta `ppaanncchhoo507@gmail.com`):

| Recurso | Valor |
| --- | --- |
| Proyecto | `crm-inteligente-2026` |
| APIs | `gmail.googleapis.com`, `pubsub.googleapis.com` (habilitadas) |
| Topic | `projects/crm-inteligente-2026/topics/gmail-push` |
| Permiso del topic | `roles/pubsub.publisher` a `serviceAccount:gmail-api-push@system.gserviceaccount.com` |
| Suscripción | `projects/crm-inteligente-2026/subscriptions/gmail-push-sub` (modo **Push**) |
| Endpoint Push | URL actual en `/tmp/lhr-current-url` (la actualiza `crm-tunnel.service`; ver abajo) |
| Cuenta autorizada | `timesearchinquiries@gmail.com` (cuenta de pruebas; token en `data/gmail/token.json`) |
| Etiquetas vigiladas | `INBOX` y `SPAM` (`GMAIL_WATCH_LABELS=INBOX,SPAM`) |

Comandos usados (referencia):

```bash
GC=~/google-cloud-sdk/bin/gcloud
$GC projects create crm-inteligente-2026 --name="CRM Inteligente"
$GC config set project crm-inteligente-2026
$GC services enable gmail.googleapis.com pubsub.googleapis.com --project=crm-inteligente-2026
$GC pubsub topics create gmail-push --project=crm-inteligente-2026
$GC pubsub topics add-iam-policy-binding gmail-push --project=crm-inteligente-2026 \
  --member='serviceAccount:gmail-api-push@system.gserviceaccount.com' \
  --role='roles/pubsub.publisher'
$GC pubsub subscriptions create gmail-push-sub --topic=gmail-push \
  --ack-deadline=60 --project=crm-inteligente-2026
```

## Único paso que no se puede hacer con `gcloud`

Google no expone por CLI ni por API pública la creación de la pantalla de consentimiento OAuth
ni de un cliente OAuth de tipo **Desktop app**. Hay que hacerlo una vez en la consola:

1. Entra en <https://console.cloud.google.com/apis/credentials?project=crm-inteligente-2026>.
2. Si es la primera vez: **OAuth consent screen** (pantalla de consentimiento) → tipo **External**
   (o Internal si es Google Workspace) → nombre de la app, correo de soporte y correo del
   desarrollador → guarda. En **Test users** añade tu propia dirección de Gmail (la cuenta que
   va a recibir los correos).
3. **Credentials → Create credentials → OAuth client ID** → tipo **Desktop app** → nombre
   (p. ej. `crm-inteligente-desktop`) → **Create** → **Download JSON**.
4. Guarda el JSON descargado como `data/gmail/credentials.json` (esa ruta está en `.gitignore`).

## Autorizar y registrar el watch

```bash
cd ~/Downloads/crm-inteligente
python3 scripts/gmail_oauth_setup.py \
  --credentials data/gmail/credentials.json \
  --topic projects/crm-inteligente-2026/topics/gmail-push \
  --login-hint timesearchinquiries@gmail.com --timeout 600
```

- `--login-hint` preselecciona la cuenta en Google y `--timeout` amplía la espera del callback
  (por defecto 600 s; el proceso queda escuchando en `127.0.0.1:8765`).
- El script imprime una URL de Google; ábrela, inicia sesión con la cuenta de Gmail del CRM y
  acepta el permiso `gmail.modify`. Si el navegador está en otra máquina, copia la URL y abre el
  callback `http://127.0.0.1:8765/` en el equipo del CRM (o usa un túnel para el puerto 8765).
- Al volver, guarda `data/gmail/token.json` (con `refresh_token`, permisos 600), llama a
  `users.watch` y muestra el `historyId` inicial y la expiración del watch.
- Exporta las variables que imprime para `crm-server` y `crm-worker`:

```bash
export GMAIL_CLIENT_ID='...'
export GMAIL_CLIENT_SECRET='...'
export GMAIL_REFRESH_TOKEN='...'
export GMAIL_TOPIC='projects/crm-inteligente-2026/topics/gmail-push'
```

El CRM renueva el access token automáticamente con el refresh token (`app/channels.py::gmail_access_token`),
así que no hay que actualizar `GMAIL_TOKEN` cada hora. `GMAIL_TOKEN` (access token fijo) sigue
funcionando si no se define el trío client/secret/refresh.

## Cómo llegan las notificaciones: Push (configurado) o Pull (sin túnel)

### Opción A — Push (ya configurado y verificado)

La suscripción `gmail-push-sub` apunta al endpoint Push vigente, que se consulta con:

```bash
~/google-cloud-sdk/bin/gcloud pubsub subscriptions describe gmail-push-sub \
  --project=crm-inteligente-2026 --format='value(pushConfig.pushEndpoint)'
```

La URL la mantiene el servicio de usuario `crm-tunnel.service` (systemd + linger), ejecutando
`scripts/crm_tunnel_supervisor.sh` con **ngrok** (`ngrok http 8000`). El authtoken de ngrok está
en `~/.config/ngrok/ngrok.yml` (permisos 600, fuera del repo). El supervisor consulta la API
local de ngrok (`http://127.0.0.1:4040/api/tunnels`), espera a que la URL pública responda `200`
en `/api/health`, **actualiza automáticamente** `pushEndpoint` con `gcloud pubsub subscriptions
modify-push-config` y escribe la URL vigente en `/tmp/tunnel-current-url` (y en
`/tmp/lhr-current-url` por compatibilidad). Si ngrok reinicia o cambia la URL, el bucle actualiza
el endpoint de nuevo.

Fallback: `scripts/pinggy_tunnel_supervisor.sh` usa Pinggy por el puerto 443 (útil si `localhost.run`
vuelve a fallar, como ocurrió cuando cerró su puerto 22, o si ngrok no está disponible). En ambos
casos es un túnel temporal de demo: si el servicio no está activo o no hay red, los mensajes
quedan retenidos en la suscripción (ack deadline 60 s) y se pueden recuperar con Pull.

Verificado el 2026-12-16: un correo real de `ppaanncchhoo507@gmail.com` a
`timesearchinquiries@gmail.com` llegó por Pub/Sub Push al webhook a través del túnel de ngrok,
JEV lo clasificó con `source=opencode` (`consulta_general`, confianza 0.93) y el CRM respondió en
el mismo hilo (`In-Reply-To`/`References`). También se verificó el health por la URL pública
(`200`) y la entrega de Pub/Sub por el endpoint actualizado.

Logs: `journalctl --user -u crm-tunnel -n 30 --no-pager`, `/tmp/crm-tunnel-supervisor.log` y
`/tmp/ngrok-agent.log`.



### Opción B — Pull (sin túnel ni URL pública)

Si el túnel no está disponible, crea una suscripción Pull sobre el mismo topic (no toca la
suscripción Push):

```bash
~/google-cloud-sdk/bin/gcloud pubsub subscriptions create gmail-push-pull \
  --topic=gmail-push --ack-deadline=60 --project=crm-inteligente-2026
```

y ejecuta el puente, que lee con `gcloud` y reenvía el payload al webhook del CRM (`GmailAdapter.parse`
sigue haciendo `history.list` + descarga + respuesta en el hilo):

```bash
python3 scripts/gmail_pull_bridge.py --once --sub gmail-push-pull
python3 scripts/gmail_pull_bridge.py --interval 5 --sub gmail-push-pull
```

Latencia: la de la Gmail API más el intervalo (5 s por defecto). Confirmar solo tras un `200`
del CRM: el puente hace ack manual de cada `ackId` únicamente cuando el reenvío tuvo éxito.

## Procesamiento seguro de la bandeja

`GmailAdapter._to_inbound` descarta (no crea conversación ni responde):

- Mensajes con etiqueta `SENT` (enviados por el propio buzón).
- Mensajes cuyo remitente es el mismo buzón, incluidas variantes `+alias` y puntos en Gmail
  (`_normalize_email`). Esto corta bucles cuando el CRM responde a una dirección propia.
- Correos automáticos, listas, newsletters y rebotes: `Auto-Submitted` distinto de `no`,
  `X-Autoreply`, `Precedence: bulk|list|junk|auto_reply`, `List-Id`/`List-Unsubscribe`,
  `multipart/report`, asuntos de *Delivery Status Notification* y remitentes
  `mailer-daemon`, `postmaster`, `no-reply`, `noreply`, `notifications`, etc.

Usa una cuenta dedicada al CRM (como `timesearchinquiries@gmail.com`), no una bandeja personal:
cualquier correo humano que llegue a `INBOX` será clasificado y respondido por los agentes.

### Cambiar de buzón

1. Detén el watch del buzón anterior para que no siga publicando en el topic:
   `POST https://gmail.googleapis.com/gmail/v1/users/me/stop` con su token (el script puede
   hacerlo llamando a la API con el `access_token` vigente).
2. Respalda `data/gmail/token.json` y `data/gmail/env.sh` (están en `.gitignore`).
3. Ejecuta `scripts/gmail_oauth_setup.py` con `--login-hint` de la cuenta nueva y guarda el
   `historyId` inicial que imprime.
4. Actualiza `channel_state` (`channel='email'`, `key='last_history_id'`) con el `historyId`
   vigente de la cuenta nueva y reinicia `crm-server` y `crm-worker` con las variables nuevas.

## Etiquetas vigiladas (INBOX y SPAM)

`users.watch` se registra con `labelIds` configurables (`scripts/gmail_oauth_setup.py --labels INBOX,SPAM`).
El script guarda `watch_labels` en `data/gmail/token.json` y `--watch-only` reutiliza esas etiquetas.

En el CRM, `GMAIL_WATCH_LABELS=INBOX,SPAM` (en el entorno de `crm-server` y `crm-worker`) hace que:

- El watch notifique cambios tanto en `INBOX` como en `SPAM`.
- `GmailAdapter._to_inbound` acepte mensajes que tengan al menos una de esas etiquetas (sigue ignorando `SENT`, remitentes propios y correos automáticos/rebotes).

JEV clasifica el **contenido** como siempre. Cuando el mensaje no es una consulta ni un reclamo
(spam, publicidad no solicitada, phishing, cadenas o avisos automáticos), JEV devuelve
`tipo_solicitud: "no_consulta"`; el orquestador registra el mensaje y la clasificación para
trazabilidad, pero **no responde ni escala a un humano**. Si un correo legítimo cae en `SPAM`
(como una consulta de un cliente), su contenido se clasifica normalmente y sí recibe respuesta.
El respaldo heurístico reconoce palabras clave típicas de spam y también asigna `no_consulta`.

## Renovar el watch

`users.watch` caduca a los 7 días como máximo. Para renovarlo sin volver a autorizar:

```bash
python3 scripts/gmail_oauth_setup.py --watch-only \
  --topic projects/crm-inteligente-2026/topics/gmail-push
```

El `historyId` inicial de cada `watch` queda en `data/gmail/token.json`. En este equipo hay un
timer de usuario ya activo (`crm-gmail-watch.timer`, diario a las 04:00, `Persistent=true`) que
ejecuta `--watch-only`; en modo `--watch-only` el script no imprime secretos.

## Probar el resultado

1. Envía un correo a la cuenta vinculada.
2. El webhook (Push) o el puente Pull lo reenvía al CRM, que consulta `users.history.list` con
   el `startHistoryId` guardado en `channel_state`.
3. El mensaje aparece en **Contactos / Conversaciones**, pasa por JEV y el agente; la respuesta
   sale por Gmail API en el mismo hilo (`In-Reply-To`, `References`, `threadId`).
4. Envío manual de prueba:

```bash
GMAIL_CLIENT_ID=... GMAIL_CLIENT_SECRET=... GMAIL_REFRESH_TOKEN=... \
GMAIL_TEST_TO=destinatario@example.com \
  python3 scripts/check_channels.py
```

## Pendiente de robustez (no bloquea)

- Validar el token OIDC de las notificaciones Push de Pub/Sub (`--push-auth-service-account`).
- Renovación automática del `watch` y del `refresh_token` (Google puede revocar el refresh token
  si la app está en modo testing y no se usa durante 7 días; en producción verifica la app).
- Adjuntos, `Cc`/`Bcc` y HTML en respuestas.
