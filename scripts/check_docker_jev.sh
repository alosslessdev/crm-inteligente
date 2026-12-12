#!/usr/bin/env bash
#
# Comprobacion de JEV dentro de Docker.
#
#  1. Construye la imagen del servicio `crm`.
#  2. Lanza un contenedor efimero y comprueba que el binario de opencode existe
#     (`opencode --version`).
#  3. Ejecuta JEV con un mensaje real e imprime el JSON de la clasificacion.
#
# Devuelve 0 si JEV clasifica el mensaje con el modelo (source = motor configurado,
# no el respaldo heuristico) y un codigo distinto con un mensaje claro si el
# contenedor no tiene red o el modelo no responde.
#
# Seguridad: NO se envia ningun dato a los servicios del usuario. El unico mensaje
# que sale del contenedor es "¿Cuanto cuesta el plan Pro?", que viaja unicamente
# hacia el proveedor del modelo configurado.
#
# Uso:
#   scripts/check_docker_jev.sh
#
set -uo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
cd "${PROJECT_DIR}"

MESSAGE='¿Cuánto cuesta el plan Pro?'
SERVICE="crm"

# Códigos de salida propios del script.
EXIT_OK=0
EXIT_BUILD=2
EXIT_NO_BINARIO=3
EXIT_SIN_RED=4
EXIT_SIN_RESPUESTA=5

log()  { printf '\033[1;34m==>\033[0m %s\n' "$*"; }
ok()   { printf '\033[1;32m OK\033[0m %s\n' "$*"; }
warn() { printf '\033[1;33mAVISO\033[0m %s\n' "$*" >&2; }
err()  { printf '\033[1;31mERROR\033[0m %s\n' "$*" >&2; }

cleanup() {
    # El contenedor efimero se crea con --rm, pero si el script muere a medias
    # se intentara igualmente quitarlo.
    docker rm -f "${CONTAINER_NAME:-}" >/dev/null 2>&1 || true
}
CONTAINER_NAME="crm-jev-check-$$"
trap cleanup EXIT INT TERM

# ---------------------------------------------------------------------------
# 0. Comprobaciones previas
# ---------------------------------------------------------------------------
if ! command -v docker >/dev/null 2>&1; then
    err "docker no esta instalado o no esta en el PATH."
    exit "${EXIT_BUILD}"
fi
if ! docker info >/dev/null 2>&1; then
    err "No hay un demonio Docker accesible (docker info fallo)."
    err "Comprueba que Docker este arrancado y que tienes permisos para usar el socket."
    exit "${EXIT_BUILD}"
fi
if ! docker compose version >/dev/null 2>&1; then
    err "El plugin 'docker compose' no esta disponible."
    exit "${EXIT_BUILD}"
fi

# ---------------------------------------------------------------------------
# 1. Construccion de la imagen
# ---------------------------------------------------------------------------
log "Construyendo la imagen del servicio '${SERVICE}'..."
if ! docker compose build "${SERVICE}"; then
    err "La construccion de la imagen fallo (docker compose build ${SERVICE})."
    exit "${EXIT_BUILD}"
fi
ok "Imagen construida."

# ---------------------------------------------------------------------------
# 2. Comprobacion del binario de opencode dentro del contenedor
# ---------------------------------------------------------------------------
log "Comprobando el binario de opencode en un contenedor efimero..."
VERSION_OUTPUT="$(docker compose run --rm --no-deps --entrypoint sh "${SERVICE}" -c '
    if [ -x "${OPENCODE_BIN:-/root/.opencode/bin/opencode}" ]; then
        "${OPENCODE_BIN}" --version && exit 0
    fi
    if command -v opencode >/dev/null 2>&1; then
        opencode --version && exit 0
    fi
    echo "NO_ENCONTRADO" >&2
    exit 1
' 2>&1)"
BIN_STATUS=$?

if [ "${BIN_STATUS}" -ne 0 ]; then
    err "El binario de opencode no esta disponible en la imagen."
    err "Salida del contenedor:"
    printf '%s\n' "${VERSION_OUTPUT}" >&2
    err "Reconstruye con red:  docker compose build --build-arg INSTALL_OPENCODE=1 ${SERVICE}"
    err "O monta un binario valido y ajusta OPENCODE_BIN."
    exit "${EXIT_NO_BINARIO}"
fi
ok "opencode disponible en la imagen: $(printf '%s' "${VERSION_OUTPUT}" | tail -n 1)"

# ---------------------------------------------------------------------------
# 3. Red del contenedor hacia el proveedor del modelo
# ---------------------------------------------------------------------------
log "Comprobando la salida a Internet del contenedor..."
NET_OUTPUT="$(docker compose run --rm --no-deps --entrypoint sh "${SERVICE}" -c '
    curl -fsS --max-time 15 -o /dev/null -w "http:%{http_code}\n" https://opencode.ai/ 2>&1
' 2>&1)"
NET_STATUS=$?

if [ "${NET_STATUS}" -ne 0 ]; then
    err "El contenedor no tiene salida a Internet (no puede alcanzar al proveedor del modelo)."
    err "Salida del contenedor:"
    printf '%s\n' "${NET_OUTPUT}" >&2
    err "Revisa el proxy/firewall del host o los DNS del servidor Docker."
    exit "${EXIT_SIN_RED}"
fi
ok "Salida a Internet disponible: $(printf '%s' "${NET_OUTPUT}" | tail -n 1)"

# ---------------------------------------------------------------------------
# 4. Clasificacion real con JEV
# ---------------------------------------------------------------------------
log "Clasificando un mensaje real con JEV..."
CLASSIFY_OUTPUT="$(docker compose run --rm --no-deps --entrypoint python "${SERVICE}" -c '
import json
import sys

from app.jev import classify

resultado = classify("¿Cuánto cuesta el plan Pro?")
print(json.dumps(resultado, ensure_ascii=False, indent=2))

# Si el motor no respondio, JEV cae al respaldo heuristico: no es una
# clasificacion real del modelo y el script debe fallar.
if resultado.get("source") == "fallback_heuristico":
    sys.exit(7)
' 2>&1)"
CLASSIFY_STATUS=$?

if [ "${CLASSIFY_STATUS}" -eq 7 ]; then
    err "El modelo no respondio: JEV devolvio el respaldo heuristico (fallback_heuristico)."
    err "Salida del contenedor:"
    printf '%s\n' "${CLASSIFY_OUTPUT}" >&2
    err "Revisa la red del contenedor, las credenciales de opencode y el modelo configurado."
    exit "${EXIT_SIN_RESPUESTA}"
fi

if [ "${CLASSIFY_STATUS}" -ne 0 ]; then
    err "La clasificacion de JEV fallo (codigo ${CLASSIFY_STATUS})."
    err "Salida del contenedor:"
    printf '%s\n' "${CLASSIFY_OUTPUT}" >&2
    exit "${EXIT_SIN_RESPUESTA}"
fi

printf '%s\n' "${CLASSIFY_OUTPUT}"
ok "JEV clasifico el mensaje correctamente."
exit "${EXIT_OK}"
