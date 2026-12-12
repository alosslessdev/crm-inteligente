# Despliegue con Docker (JEV sobre opencode)

Esta guía explica cómo levantar el CRM inteligente completo en Docker con **JEV**, el
clasificador de mensajes, funcionando sobre el motor **opencode**.

## Índice

1. [Requisitos](#requisitos)
2. [Levantar todo](#levantar-todo)
3. [Variables de entorno (`.env`)](#variables-de-entorno-env)
4. [Cómo funciona opencode dentro del contenedor](#cómo-funciona-opencode-dentro-del-contenedor)
5. [Usar Ollama en lugar de opencode](#usar-ollama-en-lugar-de-opencode)
6. [Verificar pgvector, Redis y JEV (`/api/health`)](#verificar-pgvector-redis-y-jev-apihealth)
7. [Script de comprobación](#script-de-comprobación)
8. [Problemas frecuentes](#problemas-frecuentes)
9. [Comandos útiles](#comandos-útiles)

---

## Requisitos

- Docker Engine 20.10+ con el plugin **Docker Compose v2** (`docker compose version`).
- ~1.5 GB de disco para la imagen (el binario de opencode ocupa ~200 MB) y ~2 GB para los volúmenes.
- Salida a Internet desde el host: durante el build se descarga opencode y en ejecución el
  contenedor accede al proveedor del modelo.

---

## Levantar todo

```bash
# 1. (Opcional pero recomendado) Copia y ajusta la configuración.
cp .env.example .env

# 2. Construye las imágenes y arranca postgres, redis, la API y el worker.
docker compose up --build

# 3. En otra terminal, comprueba el estado.
curl -s http://localhost:8000/api/health | python3 -m json.tool
```

La API queda disponible en <http://localhost:8000> (interfaz web en `/`, API en `/api`).
PostgreSQL (pgvector) en `localhost:5432` y Redis en `localhost:6379`.

Para empezar en segundo plano:

```bash
docker compose up --build -d
docker compose logs -f crm worker
```

Para parar (conservando los datos):

```bash
docker compose down
```

Para parar **borrando también** los volúmenes (base de datos, caché de opencode, datos):

```bash
docker compose down -v
```

---

## Variables de entorno (`.env`)

Docker Compose lee las variables del archivo `.env` en la raíz del proyecto. Todas tienen
valor por defecto, así que el despliegue funciona sin `.env`, pero en producción conviene
fijar las importantes.

| Variable | Por defecto | Descripción |
|---|---|---|
| `SECRET_KEY` | `cambiar-esta-clave-en-produccion` | Clave HMAC con la que se firman los tokens de sesión. **Cámbiala en producción.** |
| `POSTGRES_PASSWORD` | `crm` | Contraseña del usuario `postgres`. |
| `POSTGRES_DB` | `crm` | Nombre de la base de datos. |
| `POSTGRES_PORT` | `5432` | Puerto de PostgreSQL publicado en el host. Cámbialo si ya está ocupado. |
| `REDIS_PORT` | `6379` | Puerto de Redis publicado en el host. Cámbialo si ya está ocupado. |
| `API_PORT` | `8000` | Puerto de la API publicado en el host. Cámbialo si ya está ocupado. |
| `JEV_ENGINE` | `opencode` | Motor de inferencia: `opencode`, `openai` o `heuristico`. |
| `JEV_MODEL` | `opencode/deepseek-v4.1-flash-free` | Modelo que usa JEV. |
| `JEV_TIMEOUT` | `60` | Segundos máximos que JEV espera al modelo antes de caer al respaldo heurístico. |
| `OPENCODE_BIN` | `/root/.opencode/bin/opencode` | Ruta del binario de opencode dentro del contenedor. |
| `OPENCODE_WORKDIR` | `/app/data/opencode` | Directorio de trabajo de opencode (caché y datos del modelo). |
| `LLM_BASE_URL` | *(vacío)* | Endpoint compatible con OpenAI. Solo se usa con `JEV_ENGINE=openai`. |
| `LLM_API_KEY` | *(vacío)* | Credencial para `LLM_BASE_URL` (Ollama no la necesita). |
| `LLM_MODEL` | `gpt-4o-mini` | Modelo para el motor `openai`. |
| `ESCALATION_CONFIDENCE` | `0.62` | Umbral de confianza por debajo del cual se escala a humano. |
| `RAG_MIN_SCORE` | `0.16` | Puntuación mínima para recuperar un documento de la base de conocimiento. |
| `WHATSAPP_TOKEN`, `WHATSAPP_PHONE_ID` | *(vacío)* | Credenciales de WhatsApp Cloud API. |
| `GMAIL_TOKEN` | *(vacío)* | Token de Gmail para el adaptador de email. |
| `CHANNEL_WEBHOOK_TOKEN` | *(vacío)* | Token compartido para validar los webhooks de canales. |

Ejemplo mínimo de `.env` para producción:

```bash
SECRET_KEY=una-cadena-larga-y-aleatoria-cambiada-en-produccion
POSTGRES_PASSWORD=una-contrasena-fuerte
JEV_ENGINE=opencode
JEV_MODEL=opencode/deepseek-v4.1-flash-free
```

---

## Cómo funciona opencode dentro del contenedor

- El **Dockerfile** instala opencode con el instalador oficial durante el build:

  ```bash
  curl -fsSL https://opencode.ai/install | bash
  ```

  El instalador deja el binario en `/root/.opencode/bin/opencode` (se añade al `PATH`).
  La imagen final es `python:3.12-slim` con `uvicorn[standard]`, healthcheck y el `CMD`
  actuales; **no** se copia ningún entorno virtual del host.

- Si el instalador falla (por ejemplo, build sin red), **la imagen se construye igual**.
  El arranque del contenedor emite un aviso claro por stderr:

  ```text
  AVISO CRITICO: opencode no esta instalado en la imagen. JEV usara el respaldo heuristico
  hasta que se reinstale o se monte el binario.
  ```

  Para forzar la instalación o fijar una versión concreta:

  ```bash
  docker compose build --build-arg INSTALL_OPENCODE=1 crm
  docker compose build --build-arg OPENCODE_VERSION=1.0.180 crm
  ```

  Para construir deliberadamente sin el binario (por ejemplo, en una red cerrada):

  ```bash
  docker compose build --build-arg INSTALL_OPENCODE=0 crm
  ```

- **El modelo gratuito de opencode se accede por red desde el contenedor.** El proceso
  `opencode run` necesita salida HTTPS al proveedor del modelo; el host no tiene que estar
  en la misma red, solo el contenedor.

- Volúmenes relacionados con opencode:

  | Volumen | Ruta en el contenedor | Contenido |
  |---|---|---|
  | `opencode_cache` | `/root/.opencode` | Binario y configuración/cache persistentes de opencode. |
  | `crm_data` | `/app/data` | Base local de la aplicación y `OPENCODE_WORKDIR`. |

  Como el volumen `opencode_cache` se monta sobre `/root/.opencode`, si se creara vacío se
  ocultaría el binario de la imagen. El arranque lo detecta y cae automáticamente a
  `/usr/local/bin/opencode`:

  ```text
  AVISO: /root/.opencode/bin/opencode no esta disponible en este contenedor; se usara /usr/local/bin/opencode
  ```

---

## Usar Ollama en lugar de opencode

Ollama expone una API compatible con OpenAI. Para usarla **no** hace falta el binario de
opencode, solo el motor `openai`:

```bash
# .env
JEV_ENGINE=openai
LLM_BASE_URL=http://host.docker.internal:11434/v1
LLM_API_KEY=
LLM_MODEL=llama3.2
```

```bash
docker compose up --build -d
```

Detalles importantes:

- `host.docker.internal` es el nombre que resuelve al host desde dentro del contenedor. El
  `docker-compose.yml` ya lo declara vía `extra_hosts: host.docker.internal:host-gateway`,
  así que funciona en Linux sin configurar nada más.
- Ollama debe estar **escuchando en la red del host, no solo en `127.0.0.1`**. Si está
  atado solo a localhost, el contenedor no puede alcanzarlo. Opciones:
  - Arrancar Ollama con `OLLAMA_HOST=0.0.0.0:11434`.
  - O publicar el puerto en el `docker-compose.yml` de Ollama (`ports: - "11434:11434"`) y
    usar `LLM_BASE_URL=http://host.docker.internal:11434/v1` igualmente.
- Para comprobar la conexión desde el contenedor:

  ```bash
  docker compose exec crm curl -s http://host.docker.internal:11434/api/tags
  ```

- Si prefieres una imagen sin opencode para este modo:

  ```bash
  docker compose build --build-arg INSTALL_OPENCODE=0 crm
  ```

---

## Verificar pgvector, Redis y JEV (`/api/health`)

El endpoint de salud informa del estado de todos los subsistemas:

```bash
curl -s http://localhost:8000/api/health | python3 -m json.tool
```

Respuesta esperada:

```json
{
  "status": "ok",
  "jev": {
    "motor": "opencode",
    "modelo": "opencode/deepseek-v4.1-flash-free",
    "disponible": true
  },
  "canales": ["email", "gmail", "instagram", "web", "whatsapp"],
  "cola": { "backend": "redis", "pendientes": 0, "fallidos": 0 },
  "vectores": { "pgvector": true, "dimension": 256, "embeddings": "hash" }
}
```

Qué mirar:

| Campo | Significado | Valor correcto |
|---|---|---|
| `jev.disponible` | El motor configurado está disponible | `true` |
| `vectores.pgvector` | La base de datos usa la extensión `vector` | `true` |
| `cola.backend` | Backend de cola en uso | `redis` |
| `status` | Estado global | `ok` |

Comprobaciones equivalentes desde Docker:

```bash
# pgvector instalado en PostgreSQL
docker compose exec postgres psql -U postgres -d crm -c "SELECT extname FROM pg_extension WHERE extname='vector';"

# Redis respondiendo
docker compose exec redis redis-cli ping     # -> PONG

# Estado de los contenedores (todos deben estar "healthy")
docker compose ps
```

Si `vectores.pgvector` es `false`, la base de datos no es la de pgvector: revisa que
`DATABASE_URL` apunte a `postgres:5432` y no a un SQLite.

---

## Script de comprobación

`scripts/check_docker_jev.sh` automatiza la verificación de JEV dentro de Docker:

```bash
./scripts/check_docker_jev.sh
```

El script:

1. Construye la imagen (`docker compose build crm`).
2. Lanza un contenedor efímero y comprueba que el binario existe (`opencode --version`).
3. Comprueba que el contenedor tiene salida a Internet hacia el proveedor del modelo.
4. Ejecuta `jev.classify("¿Cuánto cuesta el plan Pro?")` e imprime el JSON resultante.

Devuelve código `0` si la clasificación la produce realmente el modelo. Si el binario
falta, el contenedor no tiene red o el modelo no responde, devuelve un código distinto y
explica la causa:

| Código | Significado |
|---|---|
| `0` | Todo correcto: JEV clasificó con el modelo. |
| `2` | Fallo de build o Docker no disponible. |
| `3` | El binario de opencode no está en la imagen. |
| `4` | El contenedor no tiene salida a Internet. |
| `5` | El modelo no respondió (JEV usó el respaldo heuristico). |

**Seguridad:** el script no envía ningún dato a tus servicios. El único contenido que sale
del contenedor es la frase de prueba, que viaja exclusivamente hacia el proveedor del
modelo configurado.

---

## Problemas frecuentes

### El modelo gratuito agota su cuota (`FreeUsageLimitError`, HTTP 429)

**Síntoma:** JEV responde con `source: "fallback_heuristico"` y el script devuelve el código
`5`. El proveedor responde:

```json
{"type":"error","error":{"type":"FreeUsageLimitError","message":"Free usage limit reached. Free models work in OpenCode (https://opencode.ai); subscribe to OpenCode Go to keep going: ..."}}
```

**Causa:** el modelo `opencode/deepseek-v4.1-flash-free` es gratuito pero tiene **cuota
limitada**. Al agotarla, el proveedor devuelve `429`. No es un problema de Docker ni de
configuración: es un límite del servicio.

**Diagnóstico:**

```bash
curl -s -X POST https://opencode.ai/zen/v1/chat/completions \
  -H "Content-Type: application/json" -H "Authorization: Bearer public" \
  -d '{"model":"deepseek-v4.1-flash-free","messages":[{"role":"user","content":"di hola"}]}'
```

**Soluciones:**

- **Esperar a que se libere la cuota** y volver a ejecutar el script.
- **Usar un modelo de pago** ajustando `JEV_MODEL` en el `.env`.
- **Usar Ollama en local** (ver la sección anterior), que no tiene cuota:

  ```bash
  JEV_ENGINE=openai
  LLM_BASE_URL=http://host.docker.internal:11434/v1
  LLM_MODEL=llama3.2
  ```

- Mientras tanto, la aplicación **sigue funcionando**: JEV cae al respaldo heurístico
  determinista (`app/jev.py`), de modo que los mensajes se clasifican por palabras clave
  aunque la clasificación sea menos precisa.

Ten en cuenta que opencode reintenta ante el `429` y agota `JEV_TIMEOUT` (60 s por defecto)
antes de devolver el error. Si las clasificaciones tardan en responder, baja `JEV_TIMEOUT`
en el `.env` para fallar antes.

### El contenedor no puede alcanzar al proveedor del modelo

**Síntoma:** JEV responde con `source: "fallback_heuristico"` y el script devuelve el
código `5`.

**Diagnóstico:**

```bash
# ¿Hay salida a Internet desde el contenedor?
docker compose run --rm --no-deps --entrypoint sh crm -c \
  "curl -fsS --max-time 15 -o /dev/null -w 'http:%{http_code}\n' https://opencode.ai/"

# ¿Resuelve los DNS?
docker compose run --rm --no-deps --entrypoint sh crm -c "getent hosts opencode.ai"

# ¿Salen los registros del proceso que llama al modelo?
docker compose logs crm | tail -50
```

**Causas habituales y solución:**

| Causa | Solución |
|---|---|
| Proxy corporativo | Pasa las variables al contenedor: `HTTPS_PROXY`/`HTTP_PROXY` en el `.env` y expónalas en `environment`. |
| DNS bloqueado o mal configurado | Añade `dns: [8.8.8.8, 1.1.1.1]` al servicio, o configura el daemon de Docker en `/etc/docker/daemon.json`. |
| Cortafuegos que bloquea la salida | Permite las conexiones HTTPS salientes del puente `docker0`. |
| opencode no instalado (build sin red) | Reconstruye con red: `docker compose build --build-arg INSTALL_OPENCODE=1 crm`. |
| Credenciales de opencode caducadas | opencode guarda la sesión en `~/.local/share/opencode`; borra el volumen `opencode_cache` y vuelve a autenticar: `docker compose down -v && docker compose up --build`. |

### Caché de opencode

- **Dónde vive:** el volumen `opencode_cache` en `/root/.opencode` (binario, configuración y
  sesión) y `OPENCODE_WORKDIR=/app/data/opencode` dentro de `crm_data` (datos de trabajo del
  modelo).
- **Volumen vacío que oculta el binario:** al montar `opencode_cache` sobre `/root/.opencode`
  se oculta el binario de la imagen. El arranque lo detecta y usa `/usr/local/bin/opencode`,
  pero si prefieres el binario de la imagen, borra el volumen:

  ```bash
  docker compose down -v
  docker compose up --build
  ```

- **Reset completo de la caché de opencode:**

  ```bash
  docker volume rm crm-inteligente_opencode_cache
  docker compose up --build
  ```

- **Crecimiento excesivo:** `docker system df` para ver el espacio y
  `docker volume prune` para liberar volúmenes no usados.

### Permisos del volumen

- **Síntoma:** la API responde `500` al escribir (base de datos o `OPENCODE_WORKDIR`).
  En los logs aparecen `Permission denied` sobre `/app/data`.

  ```bash
  docker compose exec crm ls -ld /app/data
  docker compose exec crm touch /app/data/prueba && rm /app/data/prueba
  ```

- **Causa:** el directorio de datos pertenece a `root` (uid 0) pero el proceso escribe con
  otro uid, o el volumen heredó permisos incorrectos de una creación anterior.

- **Solución:** el contenedor corre como `root` por defecto, así que normalmente basta con
  recrear el volumen:

  ```bash
  docker compose down -v && docker compose up --build
  ```

  Si necesitas un usuario no privilegiado, decláralo en el `Dockerfile` (`USER app`) y
  asigna el ownership del volumen:

  ```bash
  docker compose run --rm --user root crm chown -R app:app /app/data
  ```

- **Permisos del socket de Docker:** el usuario que ejecuta `docker compose` debe estar en el
  grupo `docker` (`sudo usermod -aG docker $USER`).

### `SECRET_KEY`

- **Síntoma:** `500` en el login, o tokens que se invalidan solos.

  ```bash
  docker compose logs crm | grep -i "secret\|token\|hmac"
  ```

- **Causa:** `SECRET_KEY` está en su valor por defecto (`cambiar-esta-clave-en-produccion`)
  o ha cambiado entre reinicios. La clave firma los tokens HMAC (`app/security.py`); si
  cambia, todos los tokens emitidos dejan de validar.

- **Solución:** fija una clave fuerte y estable en el `.env`:

  ```bash
  SECRET_KEY=$(python3 -c "import secrets; print(secrets.token_urlsafe(48))")
  ```

  Guárdala en el `.env` y **no la cambies** entre despliegues: cambiarla cierra sesión a
  todos los usuarios.

- **Nunca subas la clave al repositorio:** el `.gitignore` ya excluye el `.env`; compruébalo
  con `git check-ignore -v .env`.

### Los puertos del host ya están ocupados

**Síntoma:**

```text
Bind for 0.0.0.0:5432 failed: port is already allocated
```

**Causa:** ya hay otro PostgreSQL (u otro Redis) escuchando en ese puerto del host. Los
puertos publicados son configurables, así que basta con cambiarlos en el `.env`:

```bash
POSTGRES_PORT=55432
REDIS_PORT=56379
API_PORT=58000
```

```bash
docker compose up --build -d
```

Los contenedores se comunican siempre por los puertos internos (5432, 6379, 8000), así que
cambiar el puerto publicado no afecta a la conexión entre servicios.

### Otros
- **El contenedor de la API reinicia en bucle:** mira `docker compose logs crm`. Si falla al
  conectar con PostgreSQL, es que la condición de salud no se cumple: `docker compose ps`
  debe mostrar `postgres` y `redis` en `healthy`.
- **El worker no procesa la cola:** comprueba `QUEUE_BACKEND=redis` y que
  `docker compose exec redis redis-cli ping` responde `PONG`.
- **Cambiar el modelo:** edita `JEV_MODEL` en el `.env` y reinicia con
  `docker compose up -d --force-recreate crm worker` (no hace falta reconstruir la imagen).
- **Reconstruir desde cero:** `docker compose down -v && docker compose up --build`.

---

## Comandos útiles

```bash
# Estado de los servicios
docker compose ps

# Logs en vivo de la API y el worker
docker compose logs -f crm worker

# Reiniciar solo la API (sin tocar la base de datos)
docker compose restart crm

# Reconstruir tras cambiar el Dockerfile o las dependencias
docker compose up --build -d

# Validar la configuración del compose sin arrancarlo
docker compose config

# Abrir una shell en el contenedor de la API
docker compose exec crm sh

# Verificar el binario de opencode dentro de la imagen
docker compose run --rm crm opencode --version

# Tamaño de las imágenes y los volúmenes
docker system df
docker volume ls
```
