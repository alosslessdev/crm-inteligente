# syntax=docker/dockerfile:1
#
# Imagen del CRM inteligente con JEV (clasificador) funcionando sobre opencode.
#
# Etapa 1: compila las dependencias de Python en un wheels temporal (/install).
# Etapa 2: imagen final ligera (python:3.12-slim) con las dependencias ya
#           compiladas, el binario de opencode y el código de la aplicación.
#
# La imagen NO copia ningún entorno virtual del host: todo se compila dentro.

# ---------------------------------------------------------------------------
# Etapa 1: dependencias de Python
# ---------------------------------------------------------------------------
FROM python:3.12-slim AS builder

ENV PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_NO_CACHE_DIR=1 \
    PYTHONDONTWRITEBYTECODE=1

RUN apt-get update && apt-get install -y --no-install-recommends \
        build-essential \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /build
COPY requirements.txt ./
RUN pip install --prefix=/install -r requirements.txt

# ---------------------------------------------------------------------------
# Etapa 2: imagen final
# ---------------------------------------------------------------------------
FROM python:3.12-slim AS runtime

# curl: healthcheck e instalador de opencode.
# tar/unzip: el instalador de opencode descomprime el binario.
# ca-certificates: salida TLS hacia el proveedor del modelo.
RUN apt-get update && apt-get install -y --no-install-recommends \
        bash \
        ca-certificates \
        curl \
        tar \
        unzip \
    && rm -rf /var/lib/apt/lists/*

ENV HOME=/root \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    CRM_DB_PATH=/app/data/crm.db \
    SECRET_KEY=cambiar-esta-clave-en-produccion \
    JEV_ENGINE=opencode \
    JEV_MODEL=opencode/deepseek-v4.1-flash-free \
    OPENCODE_BIN=/root/.opencode/bin/opencode \
    OPENCODE_WORKDIR=/app/data/opencode \
    PATH=/root/.opencode/bin:/usr/local/bin:/usr/local/sbin:/usr/sbin:/usr/bin:/sbin:/bin

WORKDIR /app

# Dependencias ya compiladas en la etapa anterior (sin venv del host).
COPY --from=builder /install /usr/local

# ---------------------------------------------------------------------------
# opencode: instalador oficial.
#
#   curl -fsSL https://opencode.ai/install | bash
#
# Si el build no tiene red (o el instalador falla) la imagen SE CONSTRUYE IGUAL:
# se avisa por stderr y el arranque del contenedor vuelve a avisar con claridad
# que JEV cayera al respaldo heuristico.
#
# OPENCODE_VERSION permite fijar una version concreta (p. ej. "1.0.180").
# Para construir sin red:  docker build --build-arg INSTALL_OPENCODE=0 .
# ---------------------------------------------------------------------------
ARG INSTALL_OPENCODE=1
ARG OPENCODE_VERSION=""

RUN set -eu; \
    mkdir -p /root/.opencode/bin /app/data/opencode; \
    installed=0; \
    if [ "$INSTALL_OPENCODE" = "1" ]; then \
      if [ -n "$OPENCODE_VERSION" ]; then \
        echo ">>> Instalando opencode $OPENCODE_VERSION"; \
        bash -o pipefail -c "curl -fsSL https://opencode.ai/install | bash -s -- --no-modify-path --version '$OPENCODE_VERSION'" \
          || echo "AVISO: fallo el instalador oficial de opencode (version fijada); se continua sin el binario." >&2; \
      else \
        echo ">>> Instalando opencode (ultima version estable)"; \
        bash -o pipefail -c "curl -fsSL https://opencode.ai/install | bash -s -- --no-modify-path" \
          || echo "AVISO: fallo el instalador oficial de opencode (sin red?); se continua sin el binario." >&2; \
      fi; \
      if [ -x /root/.opencode/bin/opencode ]; then installed=1; fi; \
    else \
      echo ">>> INSTALL_OPENCODE=0: se omite la instalacion de opencode."; \
    fi; \
    if [ "$installed" = "1" ]; then \
      install -m 0755 /root/.opencode/bin/opencode /usr/local/bin/opencode; \
      echo ">>> opencode instalado: $(/root/.opencode/bin/opencode --version 2>&1 | head -n 1)"; \
    else \
      echo "AVISO: opencode NO esta en la imagen. JEV usara el respaldo heuristico" >&2; \
      echo "AVISO: hasta reconstruir la imagen con red o montar un binario valido." >&2; \
    fi

# Codigo de la aplicacion (sin .git, sin datos locales, sin el host).
COPY app ./app
COPY web ./web

RUN mkdir -p /app/data/opencode

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD curl -fsS http://127.0.0.1:8000/api/health || exit 1

# El arranque comprueba que el motor configurado este disponible y avisa
# claramente si no lo esta, sin impedir el arranque del servicio.
ENTRYPOINT ["/bin/sh", "-c", "if [ \"${JEV_ENGINE:-opencode}\" = \"opencode\" ]; then if [ ! -x \"${OPENCODE_BIN:-/root/.opencode/bin/opencode}\" ]; then if [ -x /usr/local/bin/opencode ]; then echo \"AVISO: ${OPENCODE_BIN:-/root/.opencode/bin/opencode} no esta disponible en este contenedor; se usara /usr/local/bin/opencode\" >&2; export OPENCODE_BIN=/usr/local/bin/opencode; else echo \"AVISO CRITICO: opencode no esta instalado en la imagen. JEV usara el respaldo heuristico hasta que se reinstale o se monte el binario.\" >&2; fi; fi; fi; exec \"$@\"", "--"]

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
