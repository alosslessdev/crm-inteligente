#!/usr/bin/env bash
# Sirve Cloudflare Clef-Flash localmente con el endpoint /v1/systemone (API Jev/SystemOne).
#
# El script es idempotente y no destructivo: solo descarga, compila y arranca el
# servidor. Nunca borra datos del usuario.
#
#   scripts/run_clef_local.sh                 # descarga (si falta), compila (si falta) y arranca
#   scripts/run_clef_local.sh --gpu           # fuerza la build con CUDA (si existe, la usa)
#   scripts/run_clef_local.sh --cpu           # fuerza la build solo CPU
#   scripts/run_clef_local.sh --skip-download # arranca sin volver a descargar
#   scripts/run_clef_local.sh --stop          # detiene el servidor
#
# Variables de entorno para el CRM (el script las imprime al arrancar):
#   CLEF_BASE_URL=http://127.0.0.1:8081/v1/systemone
#   CLEF_MODEL=clef-flash
#
set -euo pipefail

RAIZ="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
VENDOR="$RAIZ/vendor"
MODEL_DIR="$VENDOR/clef"
LLAMA_DIR="$VENDOR/llama.cpp"
PORT=8081
HOST=127.0.0.1
QUANT="Q4_K_M"
MODEL_NAME="clef-flash"
SKIP_DOWNLOAD=0
ACCION="start"
# auto | gpu | cpu
MODO="auto"
TIMEOUT_ESPERA=300

# Commit de merge del PR que añade el modelo de decisión y el endpoint /v1/systemone.
LLAMA_COMMIT="99b95488cac0f00ce3f05af113a8c1e287753f87"
LLAMA_REPO="https://github.com/ggml-org/llama.cpp"
HF_REPO="ggml-org/Clef-Flash-GGUF"
HF_URL="https://huggingface.co/${HF_REPO}/resolve/main"
CUDA_ARCHS="${CLEF_CUDA_ARCHS:-86}"

# Espacio mínimo libre que debe quedar tras descargar (en bytes).
MIN_ESPACIO_LIBRE=$((${CLEF_MIN_FREE_GB:-8} * 1024 * 1024 * 1024))

log()  { printf '[clef] %s\n' "$*"; }
err()  { printf '[clef] ERROR: %s\n' "$*" >&2; }
die()  { err "$*"; exit 1; }

uso() {
    cat <<'FIN'
Uso: scripts/run_clef_local.sh [opciones]

Opciones:
  --model-dir RUTA     Directorio del modelo GGUF (por defecto vendor/clef)
  --port PUERTO        Puerto de escucha (por defecto 8081)
  --quant CUANT        Cuantización del GGUF (por defecto Q4_K_M)
  --gpu                Usar la build con CUDA (si existe; por defecto auto)
  --cpu                Usar la build solo CPU
  --timeout SEGUNDOS   Espera máxima de arranque (por defecto 300)
  --skip-download      No descargar el modelo; solo compilar y arrancar
  --stop               Detener el servidor y salir
  -h, --help           Mostrar esta ayuda

Variables de entorno:
  CLEF_MIN_FREE_GB     Espacio libre mínimo tras descargar (por defecto 8)
  CLEF_THREADS         Hilos del servidor (por defecto: nproc)
  CLEF_CTX_SIZE        Contexto total (por defecto 8192)
  CLEF_UBATCH_SIZE     Tamaño de batch físico; debe caber el prompt completo
                       (por defecto 2048, necesario para las 6 preguntas del CRM)
  CLEF_PARALLEL        Ranuras en paralelo (por defecto 2)
  CLEF_N_GPU_LAYERS    Capas a descargar en GPU (por defecto 14: deja VRAM libre para
                       Ollama; con 28 la GPU queda llena y otros modelos locales no cargan;
                       999 = todo, 0 = solo CPU)
  CLEF_CUDA_ARCHS      Arquitecturas CUDA a compilar (por defecto 86 = RTX 3060)
  CLEF_BUILD_DIR       Nombre del directorio de build a usar
FIN
}

while [[ $# -gt 0 ]]; do
    case "$1" in
        --model-dir)      MODEL_DIR="$2"; shift 2 ;;
        --port)           PORT="$2"; shift 2 ;;
        --quant)          QUANT="$2"; shift 2 ;;
        --gpu)            MODO="gpu"; shift ;;
        --cpu)            MODO="cpu"; shift ;;
        --timeout)        TIMEOUT_ESPERA="$2"; shift 2 ;;
        --skip-download)  SKIP_DOWNLOAD=1; shift ;;
        --stop)           ACCION="stop"; shift ;;
        -h|--help)        uso; exit 0 ;;
        *)                err "opción desconocida: $1"; uso; exit 2 ;;
    esac
done

ARCHIVO_MODELO="${MODEL_DIR}/Clef-Flash-${QUANT}.gguf"
LOG_SERVIDOR="${MODEL_DIR}/server.log"
PID_FILE="${MODEL_DIR}/server.pid"
BASE_URL="http://${HOST}:${PORT}/v1/systemone"

# ------------------------------------------------------------------ stop --
detener_servidor() {
    local parado=0
    if [[ -f "$PID_FILE" ]]; then
        local pid
        pid="$(cat "$PID_FILE" 2>/dev/null || true)"
        if [[ -n "$pid" ]] && kill -0 "$pid" 2>/dev/null; then
            log "deteniendo servidor (pid $pid)"
            kill "$pid" 2>/dev/null || true
            for _ in $(seq 1 20); do
                kill -0 "$pid" 2>/dev/null || break
                sleep 0.5
            done
            kill -0 "$pid" 2>/dev/null && kill -9 "$pid" 2>/dev/null || true
            parado=1
        fi
        rm -f "$PID_FILE"
    fi
    # Respaldo: cualquier llama-server de este modelo en este puerto.
    local pids
    pids="$(pgrep -f "llama-server --model .*Clef-Flash.*--port ${PORT}" || true)"
    if [[ -n "$pids" ]]; then
        log "deteniendo procesos llama-server restantes: $pids"
        # shellcheck disable=SC2086
        kill $pids 2>/dev/null || true
        sleep 1
        # shellcheck disable=SC2086
        kill -9 $pids 2>/dev/null || true
        parado=1
    fi
    if [[ "$parado" == "1" ]]; then
        log "servidor detenido"
    else
        log "no hay servidor activo en el puerto ${PORT}"
    fi
}

if [[ "$ACCION" == "stop" ]]; then
    detener_servidor
    exit 0
fi

# ---------------------------------------------------------- comprobaciones --
command -v curl >/dev/null 2>&1 || die "falta 'curl' (necesario para descargar el modelo)"

if ! command -v cmake >/dev/null 2>&1; then
    err "'cmake' no está instalado."
    err "Instálalo sin sudo, por ejemplo:"
    err "  mkdir -p ~/.local/bin && cd /tmp"
    err "  curl -L -o cmake.tar.gz https://github.com/Kitware/CMake/releases/download/v3.31.6/cmake-3.31.6-linux-x86_64.tar.gz"
    err "  tar xzf cmake.tar.gz && cp -r cmake-3.31.6-linux-x86_64/bin/* ~/.local/bin/"
    err "  export PATH=\"\$HOME/.local/bin:\$PATH\""
    exit 1
fi

if [[ ! -x "$LLAMA_DIR/build/bin/llama-server" && ! -x "$LLAMA_DIR/build-cuda/bin/llama-server" ]]; then
    command -v git >/dev/null 2>&1 || die "falta 'git' (necesario para clonar llama.cpp)"
    command -v make >/dev/null 2>&1 || command -v ninja >/dev/null 2>&1 \
        || die "falta 'make' o 'ninja' para compilar llama.cpp"
fi

mkdir -p "$MODEL_DIR"

# ---------------------------------------------------------------- modelo --
descargar_modelo() {
    if [[ -f "$ARCHIVO_MODELO" ]]; then
        log "modelo ya presente: $ARCHIVO_MODELO"
        return 0
    fi
    if [[ "$SKIP_DOWNLOAD" == "1" ]]; then
        die "falta el modelo $ARCHIVO_MODELO y se pasó --skip-download"
    fi

    local url="${HF_URL}/Clef-Flash-${QUANT}.gguf"
    local tam
    tam="$(curl -sSIL "$url" | awk 'BEGIN{IGNORECASE=1} /^x-linked-size:/{gsub("\r","");print $2}' | tail -1)"
    [[ -z "$tam" ]] && tam="$(curl -sSIL "$url" | awk 'BEGIN{IGNORECASE=1} /^content-length:/{gsub("\r","");print $2}' | tail -1)"
    [[ -z "$tam" ]] && die "no se pudo determinar el tamaño de $url"

    local libre_actual
    libre_actual="$(df -B1 --output=avail "$(dirname "$ARCHIVO_MODELO")" | tail -1 | tr -d ' ')"
    local libre_despues=$((libre_actual - tam))
    log "modelo: Clef-Flash-${QUANT}.gguf ($(numfmt --to=iec "$tam"))"
    log "espacio libre actual: $(numfmt --to=iec "$libre_actual") | tras descargar: $(numfmt --to=iec "$libre_despues")"
    if (( libre_despues < MIN_ESPACIO_LIBRE )); then
        die "no hay espacio suficiente: quedarían $(numfmt --to=iec "$libre_despues") libres y se exigen $((MIN_ESPACIO_LIBRE / 1024 / 1024)) GB de margen. Usa --model-dir en otro disco."
    fi

    log "descargando (curl -L, reanudable)..."
    curl -L --retry 5 --retry-delay 3 -C - -o "$ARCHIVO_MODELO" "$url"
    log "descarga completa: $ARCHIVO_MODELO"
}

descargar_modelo

# ----------------------------------------------------------- compilación --
# build-cuda: GPU (preferido si existe). build: solo CPU (siempre presente como respaldo).
BUILD_DIR_CPU="${CLEF_BUILD_DIR_CPU:-build}"
BUILD_DIR_GPU="${CLEF_BUILD_DIR_GPU:-build-cuda}"

binario_de() { echo "$LLAMA_DIR/$1/bin/llama-server"; }

compilar_build() {
    local dir="$1" con_cuda="$2"
    if [[ -x "$LLAMA_DIR/$dir/bin/llama-server" ]]; then
        log "llama-server ya compilado en $LLAMA_DIR/$dir/bin"
        return 0
    fi

    if [[ ! -d "$LLAMA_DIR/.git" ]]; then
        log "clonando llama.cpp (commit ${LLAMA_COMMIT:0:10})..."
        git clone --filter=blob:none --no-checkout "$LLAMA_REPO" "$LLAMA_DIR"
    fi

    log "checkout del commit $LLAMA_COMMIT"
    git -C "$LLAMA_DIR" fetch --depth 1 origin "$LLAMA_COMMIT"
    git -C "$LLAMA_DIR" checkout -q "$LLAMA_COMMIT"

    log "configurando build $dir (CUDA=$con_cuda)..."
    # LLAMA_USE_PREBUILT_UI=OFF evita la descarga de la WebUI, que en este commit
    # descarga assets más nuevos que no validan contra el árbol de assets esperado.
    local -a args=(
        -S "$LLAMA_DIR" -B "$LLAMA_DIR/$dir"
        -DLLAMA_CURL=OFF
        -DLLAMA_USE_PREBUILT_UI=OFF
        -DLLAMA_BUILD_UI=OFF
        -DCMAKE_POLICY_VERSION_MINIMUM=3.5
    )
    if [[ "$con_cuda" == "ON" ]]; then
        args+=(-DGGML_CUDA=ON "-DCMAKE_CUDA_ARCHITECTURES=${CUDA_ARCHS}")
    else
        args+=(-DGGML_CUDA=OFF)
    fi
    cmake "${args[@]}"

    log "compilando llama-server ($dir) con $(nproc) hilos..."
    cmake --build "$LLAMA_DIR/$dir" --target llama-server -j"$(nproc)"
    log "compilación terminada: $LLAMA_DIR/$dir/bin/llama-server"
}

# Selección del build: GPU si está disponible (o si se pide), si no CPU.
BUILD_DIR=""
BUILD_ACTIVO=""
seleccionar_build() {
    if [[ "$MODO" == "gpu" ]]; then
        [[ -x "$(binario_de "$BUILD_DIR_GPU")" ]] \
            || die "no hay build con CUDA en $LLAMA_DIR/$BUILD_DIR_GPU; compílalo o usa --cpu"
        BUILD_DIR="$BUILD_DIR_GPU"; BUILD_ACTIVO="gpu"
    elif [[ "$MODO" == "cpu" ]]; then
        BUILD_DIR="$BUILD_DIR_CPU"; BUILD_ACTIVO="cpu"
    else
        if [[ -x "$(binario_de "$BUILD_DIR_GPU")" ]]; then
            BUILD_DIR="$BUILD_DIR_GPU"; BUILD_ACTIVO="gpu"
        else
            BUILD_DIR="$BUILD_DIR_CPU"; BUILD_ACTIVO="cpu"
        fi
    fi
}

seleccionar_build

if [[ ! -x "$(binario_de "$BUILD_DIR")" ]]; then
    if [[ "$BUILD_ACTIVO" == "gpu" ]]; then
        log "no hay build con CUDA; compilando..."
        compilar_build "$BUILD_DIR_GPU" ON
    else
        compilar_build "$BUILD_DIR_CPU" OFF
    fi
fi

# Si estamos en GPU pero no hay build CUDA, compilamos la de CPU como respaldo.
if [[ ! -x "$(binario_de "$BUILD_DIR")" ]]; then
    log "no se pudo usar el build $BUILD_DIR; recurriendo a la build solo CPU"
    compilar_build "$BUILD_DIR_CPU" OFF
    BUILD_DIR="$BUILD_DIR_CPU"; BUILD_ACTIVO="cpu"
fi

# --------------------------------------------------------------- arranque --
if curl -sS -o /dev/null --max-time 3 "http://${HOST}:${PORT}/health" 2>/dev/null; then
    log "ya hay un servidor escuchando en ${HOST}:${PORT}; no se arranca otro"
    log "URL base para el CRM: ${BASE_URL}"
    exit 0
fi

THREADS="${CLEF_THREADS:-$(nproc)}"
CTX_SIZE="${CLEF_CTX_SIZE:-8192}"
UBATCH_SIZE="${CLEF_UBATCH_SIZE:-2048}"
PARALLEL="${CLEF_PARALLEL:-2}"
N_GPU_LAYERS="${CLEF_N_GPU_LAYERS:-14}"

ARRANQUE=("$LLAMA_DIR/$BUILD_DIR/bin/llama-server"
    --model "$ARCHIVO_MODELO"
    --host "$HOST"
    --port "$PORT"
    --threads "$THREADS"
    --ctx-size "$CTX_SIZE"
    --ubatch-size "$UBATCH_SIZE"
    --parallel "$PARALLEL")

if [[ "$BUILD_ACTIVO" == "gpu" ]]; then
    ARRANQUE+=(--n-gpu-layers "$N_GPU_LAYERS")
fi

log "arrancando llama-server en ${HOST}:${PORT} (build=$BUILD_DIR gpu=$BUILD_ACTIVO n_gpu_layers=$N_GPU_LAYERS hilos=$THREADS ctx=$CTX_SIZE ubatch=$UBATCH_SIZE parallel=$PARALLEL)"
nohup "${ARRANQUE[@]}" > "$LOG_SERVIDOR" 2>&1 &

echo $! > "$PID_FILE"
log "pid $(cat "$PID_FILE") | log: $LOG_SERVIDOR"

log "esperando a que el modelo esté cargado (máx ${TIMEOUT_ESPERA}s)..."
listo=0
for _ in $(seq 1 "$TIMEOUT_ESPERA"); do
    codigo="$(curl -sS -o /dev/null -w '%{http_code}' --max-time 3 "http://${HOST}:${PORT}/health" 2>/dev/null || echo 000)"
    if [[ "$codigo" == "200" ]]; then
        listo=1
        break
    fi
    if ! kill -0 "$(cat "$PID_FILE")" 2>/dev/null; then
        err "el servidor murió durante el arranque; últimas líneas del log:"
        tail -20 "$LOG_SERVIDOR" >&2 || true
        exit 1
    fi
    sleep 1
done
[[ "$listo" == "1" ]] || { err "el servidor no respondió en ${TIMEOUT_ESPERA}s; revisa $LOG_SERVIDOR"; exit 1; }

log "servidor listo"
log "URL base para el CRM: ${BASE_URL}"
log "comprobación rápida:"
curl -sS "$BASE_URL" \
    -H 'Content-Type: application/json' \
    -d "{\"model\":\"${MODEL_NAME}\",\"state\":\"Quiero cancelar mi suscripción, me han cobrado dos veces\",\"questions\":{\"intencion\":{\"type\":\"choice\",\"instructions\":\"¿Qué intención tiene el cliente?\",\"criteria\":{\"cancelacion\":\"Cancelar o restaurar un cobro\",\"consulta\":\"Consultar información\",\"queja\":\"Reclamar por un problema\"}},\"urgencia\":{\"type\":\"score\",\"instructions\":\"¿Cuál es la urgencia?\",\"criteria\":[\"baja\",\"media\",\"alta\"]}}}" \
    | head -c 2000
echo
