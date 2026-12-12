# Clef-Flash local (`/v1/systemone`)

Servir **Cloudflare Clef-Flash** (9B, modelo de decisión) en local con el endpoint
`POST /v1/systemone` (API **Jev/SystemOne**) y conectarlo al CRM como motor `JEV_ENGINE=clef`.

Estado: **funcionando en esta máquina** (RTX 3060 6 GB, inferencia en GPU con offload parcial).

---

## 1. Requisitos de hardware (medidos en esta máquina)

| Recurso | Valor medido | Nota |
|---|---|---|
| CPU | 12 hilos | `nproc` = 12 |
| RAM total | 19 GiB | `MemTotal` = 20318872 kB |
| RAM disponible (con el servidor en marcha) | 10.5 GiB | `MemAvailable` = 10959652 kB |
| GPU | NVIDIA GeForce RTX 3060, **6144 MiB VRAM** | `nvidia-smi` |
| VRAM usada por el servidor (28 capas) | **5763 MiB** | queda ~94 MiB libres |
| RAM usada por el servidor (RSS) | **3.55 GiB** | el resto del modelo se lee de disco/RAM |
| Disco `/` | 350 GB totales, **11.26 GiB libres** (97 % usado) | insuficiente para el modelo |
| Disco usado para `vendor/` | `/mnt/vmroot` (469 GB, 89 GB libres) | `vendor/clef` y `vendor/llama.cpp` son symlinks |
| CUDA | nvcc 13.4.92 en `/opt/cuda/bin/nvcc` | driver 615.78.08 |
| Herramientas | cmake 4.4.5, gcc 16.2.1, git 2.56.0, curl, make, ninja | todas presentes, **no hizo falta instalar nada** |
| Ollama | 0.34.4 | anterior a 0.35.1, la mínima para Clef; **no sirve por la vía de Ollama** |

**Disco:** el GGUF Q4_K_M ocupa 6.27 GiB. En `/` no cabría dejando 8 GB de margen
(11.26 − 6.27 = 4.99 GiB), así que `vendor/` apunta a `/mnt/vmroot`. El script comprueba el
espacio y aborta si no queda el margen configurado (`CLEF_MIN_FREE_GB`, 8 GB por defecto).

**RAM:** con la build de CPU el proceso llegaba a ~10.2 GiB de RSS. Con GPU son 3.55 GiB,
porque 28 de las capas del modelo residen en VRAM.

**VRAM y otros modelos en local:** con 28 capas la GPU queda prácticamente llena (~94 MiB
libres) y Ollama ya no puede cargar ni el modelo de embeddings (`nomic-embed-text`) ni el modelo
de los agentes. Si el CRM usa también Ollama, baja las capas para dejarle sitio:

```bash
CLEF_N_GPU_LAYERS=14 bash scripts/run_clef_local.sh --gpu
```

Medido con 14 capas: **3664 MiB** en VRAM y **0,78 s por decisión** (incluso más rápido que con
28, por la menor presión de memoria), dejando ~2,4 GiB para que Ollama cargue el modelo de
embeddings y el de los agentes. Es la configuración recomendada cuando Clef y Ollama conviven en
la misma máquina.

---

## 2. Puesta en marcha

```bash
cd ~/Downloads/crm-inteligente

# Descarga el modelo, compila llama-server y arranca el servidor.
scripts/run_clef_local.sh --gpu

# Detenerlo.
scripts/run_clef_local.sh --stop
```

El script imprime siempre la URL base que debe usar el CRM:

```
[clef] servidor listo
[clef] URL base para el CRM: http://127.0.0.1:8081/v1/systemone
```

### Qué hace el script

1. Comprueba que `curl` y `cmake` existen (si falta `cmake`, indica cómo instalarlo **sin sudo**
   en `~/.local/bin`; en esta máquina no hizo falta).
2. Comprueba el espacio libre antes de descargar; aborta si no queda `CLEF_MIN_FREE_GB` (8 GB).
3. Descarga `Clef-Flash-Q4_K_M.gguf` (6 732 781 824 bytes) con `curl -L -C -` (reanudable).
4. Clona `llama.cpp` y hace checkout del merge commit del PR que añade Clef:
   `99b95488cac0f00ce3f05af113a8c1e287753f87` (*model: add support for clef decision model
   (text-only) (#29831)*).
5. Compila `llama-server` (build `build-cuda` con CUDA, `build` solo CPU).
6. Arranca el servidor con `nohup`, espera a que `/health` devuelva 200 y ejecuta una
   comprobación.

### Opciones

| Opción | Efecto |
|---|---|
| `--gpu` | Usa la build con CUDA (`build-cuda`). |
| `--cpu` | Usa la build solo CPU (`build`). |
| `--model-dir RUTA` | Directorio del GGUF (por defecto `vendor/clef`). |
| `--port PUERTO` | Puerto de escucha (por defecto 8081). |
| `--quant CUANT` | Cuantización (por defecto `Q4_K_M`). |
| `--timeout SEGUNDOS` | Espera máxima de arranque (por defecto 300). |
| `--skip-download` | No descarga el modelo. |
| `--stop` | Detiene el servidor. |

Variables de entorno: `CLEF_MIN_FREE_GB`, `CLEF_THREADS`, `CLEF_CTX_SIZE`, `CLEF_UBATCH_SIZE`,
`CLEF_PARALLEL`, `CLEF_N_GPU_LAYERS`, `CLEF_CUDA_ARCHS`, `CLEF_BUILD_DIR`.

### Dejarlo como servicio

El script lo arranca con `nohup`, así que sobrevive al cierre de la terminal, pero no a que lo
mate el proceso supervisor de la sesión. Para que el servidor esté siempre disponible, lánzalo
como servicio con el mismo binario:

```bash
cd ~/Downloads/crm-inteligente
vendor/llama.cpp/build-cuda/bin/llama-server \
  --model vendor/clef/Clef-Flash-Q4_K_M.gguf \
  --host 127.0.0.1 --port 8081 --threads 12 \
  --ctx-size 8192 --ubatch-size 2048 --parallel 2 --n-gpu-layers 14
```

Es la configuración que usa el CRM en esta máquina: `--n-gpu-layers 14` deja VRAM para Ollama y
`--ubatch-size 2048` es obligatorio (con el valor por defecto de 512 el prompt completo del CRM
no cabe en un batch).

---

## 3. Comandos exactos usados

### Compilación

```bash
# Solo CPU
cmake -B build -DGGML_CUDA=OFF -DLLAMA_CURL=OFF \
      -DLLAMA_USE_PREBUILT_UI=OFF -DLLAMA_BUILD_UI=OFF \
      -DCMAKE_POLICY_VERSION_MINIMUM=3.5
cmake --build build --target llama-server -j$(nproc)

# Con CUDA (RTX 3060 = sm_86)
cmake -B build-cuda -DGGML_CUDA=ON -DCMAKE_CUDA_ARCHITECTURES=86 -DLLAMA_CURL=OFF \
      -DLLAMA_USE_PREBUILT_UI=OFF -DLLAMA_BUILD_UI=OFF \
      -DCMAKE_POLICY_VERSION_MINIMUM=3.5
cmake --build build-cuda --target llama-server -j$(nproc)
```

Notas de la compilación en este commit:

- `LLAMA_USE_PREBUILT_UI=OFF` es **necesario**: el script de assets de la WebUI descarga de
  Hugging Face una versión más nueva que no valida contra el árbol de assets que espera este
  commit y el build falla con `UI: missing required asset(s)`. La WebUI no hace falta para la
  API. El servidor funciona sin ella.
- `LLAMA_CURL` está ya deprecado en este commit (`llama_option_depr`); no tiene efecto.
- `-DCMAKE_POLICY_VERSION_MINIMUM=3.5` evita que CMake 4.4 rechace el `cmake_minimum_required`
  del proyecto.
- El build de CUDA tardó ~25 min; el de CPU ~4 min.

### Arranque

```bash
vendor/llama.cpp/build-cuda/bin/llama-server \
    --model vendor/clef/Clef-Flash-Q4_K_M.gguf \
    --host 127.0.0.1 --port 8081 \
    --threads 12 --ctx-size 8192 --ubatch-size 2048 --parallel 2 \
    --n-gpu-layers 28
```

`--ubatch-size 2048` es obligatorio: el prompt completo de las 6 preguntas del CRM son
1101 tokens y Clef evalúa **todas las preguntas en un único batch**, que debe caber en
`--ubatch-size`. Con el valor por defecto (512) el servidor responde
`500 input (1101 tokens) is too large to process. increase the physical batch size`.

---

## 4. Latencia medida

Medido con `curl -w '%{time_total}'` sobre el mismo `curl` de ejemplo, con el servidor ya
arrancado.

| Escenario | CPU (solo CPU) | GPU (28 capas, RTX 3060 6 GB) |
|---|---|---|
| Arranque hasta `/health` 200 (modelo cargado) | **3.5 – 3.9 s** | **3.9 s** |
| Primera petición tras arrancar | **8.4 s** | **0.99 s** |
| Peticiones en caliente (2 preguntas, 254 tokens) | **7.7 – 8.4 s** | **0.86 – 0.96 s** |
| Esquema completo del CRM (6 preguntas, 1101 tokens) | **34 – 43 s** | **1.01 – 2.06 s** |
| 2 peticiones CRM simultáneas | 33.6 s / 56.1 s (la 2.ª roza el timeout) | **0.92 s / 1.81 s** |

Recursos durante la inferencia en GPU: **VRAM 5763 MiB** de 6144 MiB, **RSS 3.55 GiB**,
`MemAvailable` 10.5 GiB.

**Por qué en CPU es tan lento:** Clef-Flash es un modelo de 9B parámetros. En CPU, con 12
hilos, el prefill de ~1101 tokens y la evaluación de todas las opciones de las 6 preguntas
cuesta 34-43 s. Es la causa de que la evaluación de 40 casos se caiga al respaldo heurístico
y de que el chat tarde minutos: los clientes abortan por timeout antes de recibir la
respuesta. Con GPU la misma petición tarda ~1-2 s.

**Consecuencia para la configuración:** aunque con GPU el timeout de 60 s sobra, si se usa la
build de CPU hay que subirlo:

```bash
CLEF_TIMEOUT=180
```

---

## 5. Configuración del CRM

En `.env` (o `docker-compose.yml` si corre en Docker):

```bash
# Motor de clasificación: el modelo de decisiones de Cloudflare.
JEV_ENGINE=clef

# URL base del servidor Jev/SystemOne (la imprime el script).
CLEF_BASE_URL=http://127.0.0.1:8081/v1/systemone

# Nombre del modelo.
CLEF_MODEL=clef-flash

# Timeout: subirlo si el servidor va en CPU (ver §4).
CLEF_TIMEOUT=180

# Umbral de probabilidad de escalado del modelo (respuesta `noul`).
CLEF_ESCALATION_PROBABILITY=0.7
```

El cliente ya existe en `app/jev_client.py` (`build_request`, `classify`) y `app/config.py`
ya lee `CLEF_BASE_URL`, `CLEF_MODEL` y `CLEF_TIMEOUT`. `app/jev.py` enruta a `clef` cuando
`JEV_ENGINE=clef`.

### Latencia: CPU frente a GPU

Resumen de lo medido en esta máquina (RTX 3060 6 GB, 12 hilos de CPU). El detalle completo
está en §4.

| Escenario | CPU (`--cpu`) | GPU (`--gpu`, 28 capas) |
|---|---|---|
| Arranque hasta `/health` 200 | 3.5 – 3.9 s | 3.9 s |
| Primera petición | 8.4 s | 0.99 s |
| Peticiones en caliente (2 preguntas) | 7.7 – 8.4 s | 0.33 – 0.96 s |
| **Esquema completo del CRM (6 preguntas)** | **34 – 43 s** | **1.01 – 2.06 s** |
| 2 peticiones CRM simultáneas | 33.6 s / 56.1 s | 0.92 s / 1.81 s |
| VRAM durante la inferencia | 0 MiB | 5745 – 5763 MiB de 6144 |
| RAM durante la inferencia (RSS) | ~10.2 GiB | ~3.55 GiB |

### Por qué existen `CLEF_TIMEOUT` y `CLEF_ESCALATION_PROBABILITY`

**`CLEF_TIMEOUT` — reintento ante 503.** Mientras el servidor carga el modelo responde
`HTTP 503 {"error":{"message":"Loading model","type":"unavailable_error","code":503}}`
(comprobado en esta máquina). El cliente `app/jev_client.py` (`_post_with_retry`) reintenta
automáticamente ante `429`, `500`, `502` y `503` con espera creciente (3 s → 15 s) **hasta que
se agota `CLEF_TIMEOUT`**; si se agota, lanza `InferenceError` y el clasificador cae al
respaldo heurístico, marcado con `source: "fallback_heuristico"`. Por eso el arranque en frío
no se pierde: basta con que `CLEF_TIMEOUT` cubra el tiempo de carga del modelo. Con la build
de CPU ese valor tiene que ser alto (180 s), porque cada decisión tarda 30-50 s; con GPU,
60 s de sobra.

**`CLEF_ESCALATION_PROBABILITY` — umbral de la respuesta `noul`.** La pregunta "¿hace falta que
intervenga una persona?" es de tipo `noul` y el modelo devuelve una **probabilidad de que sea
cierto** (`noul` = 0.945 en el ejemplo de §6). El cliente marca `requiere_autorizacion` cuando
esa probabilidad supera `CLEF_ESCALATION_PROBABILITY` (0.7 por defecto en `app/config.py`), y
no con 0.5: un umbral de 0.5 hace que el modelo escale de más. Este umbral es independiente
del `ESCALATION_CONFIDENCE` (0.62), que es el umbral de **confianza de la intención** usado
por la política de escalado de `app/jev.py`.

Comprobación de extremo a extremo con el cliente real del CRM:

```python
import os
os.environ["JEV_ENGINE"] = "clef"
os.environ["CLEF_BASE_URL"] = "http://127.0.0.1:8081/v1/systemone"
os.environ["CLEF_MODEL"] = "clef-flash"
from app.jev_client import classify
print(classify("Quiero cancelar mi suscripción, me han cobrado dos veces", "web", "Ana"))
```

Salida real:

```json
{
  "intent": "cancelacion",
  "category": "postventa",
  "priority": "alta",
  "tipo_solicitud": "reclamo",
  "confidence": 0.669,
  "agente_sugerido": "humano",
  "requiere_autorizacion": true,
  "entidades": {},
  "razon": "decisión del modelo Jev/SystemOne",
  "source": "clef",
  "probabilidad_escalado": 0.945
}
```

> Si `JEV_ENGINE=clef` pero los agentes ejecutores necesitan un modelo **generativo**,
>Clef no sirve: define `AGENT_ENGINE=opencode` (o `openai`) para los agentes y deja
> `JEV_ENGINE=clef` solo para la clasificación.

---

## 6. Salida real de la llamada a `/v1/systemone`

### Llamada de ejemplo

```bash
curl -sS http://127.0.0.1:8081/v1/systemone -H 'Content-Type: application/json' \
  -d '{"model":"clef-flash","state":"Quiero cancelar mi suscripción, me han cobrado dos veces","questions":{"intencion":{"type":"choice","instructions":"¿Qué intención tiene el cliente?","criteria":{"cancelacion":"Cancelar o restaurar un cobro","consulta":"Consultar información","queja":"Reclamar por un problema"}},"urgencia":{"type":"score","instructions":"¿Cuál es la urgencia?","criteria":["baja","media","alta"]}}}'
```

Respuesta real (servidor en GPU, 0.96 s):

```json
{
  "model": "/home/asdf/Downloads/crm-inteligente/vendor/clef/Clef-Flash-Q4_K_M.gguf",
  "answers": {
    "intencion": {
      "type": "choice",
      "choice": "queja",
      "probabilities": {
        "cancelacion": 0.25658818293241065,
        "consulta": 0.00811710689302096,
        "queja": 0.7352947101745684
      },
      "confidence": 0.6029420652618526
    },
    "urgencia": {
      "type": "score",
      "score": 1.8886134157887826,
      "legend": {
        "0": "baja",
        "1": "media",
        "2": "alta"
      },
      "probabilities": {
        "0": 0.023873750521649497,
        "1": 0.06363908316791855,
        "2": 0.912487166310432
      },
      "confidence": 0.8329201236831737
    }
  },
  "usage": {
    "input_tokens": 254,
    "output_tokens": 0
  }
}
```

### Esquema completo del CRM (6 preguntas, 1101 tokens)

Respuesta real (1.84 s):

```json
{
  "model": "/home/asdf/Downloads/crm-inteligente/vendor/clef/Clef-Flash-Q4_K_M.gguf",
  "answers": {
    "intent": {
      "type": "choice",
      "choice": "cancelacion",
      "probabilities": {
        "actualizar_contacto": 0.0023901819863833703,
        "cancelacion": 0.7019135622357425,
        "consulta_general": 0.016291730803079264,
        "consulta_pedido": 0.0018235565441889845,
        "cotizacion": 0.0017152928586680455,
        "dato_sensible": 0.001340479077018374,
        "queja": 0.248261386124197,
        "saludo": 0.0014186643860375947,
        "solicita_humano": 0.015736371313937368,
        "soporte_tecnico": 0.009108774670747487
      },
      "confidence": 0.6687928469286029
    },
    "category": {
      "type": "choice",
      "choice": "postventa",
      "probabilities": {
        "general": 0.2158591672370267,
        "postventa": 0.37134744415241794,
        "soporte": 0.23693212501038263,
        "ventas": 0.17586126360017265
      },
      "confidence": 0.16179659220322393
    },
    "priority": {
      "type": "score",
      "score": 1.9440919318153964,
      "legend": { "0": "baja", "1": "media", "2": "alta" },
      "probabilities": {
        "0": 0.0067538517031862245,
        "1": 0.042400364778231524,
        "2": 0.9508457835185824
      },
      "confidence": 0.9161378977230941
    },
    "tipo_solicitud": {
      "type": "choice",
      "choice": "reclamo",
      "probabilities": {
        "accion": 0.007429111786053127,
        "consulta": 0.0023641380129251367,
        "reclamo": 0.971680277184332,
        "saludo": 0.0018156163267992627,
        "seguimiento": 0.002581384901518347,
        "soporte": 0.012363764274138213,
        "venta": 0.0017657075142336488
      },
      "confidence": 0.9669603233817207
    },
    "agente": {
      "type": "choice",
      "choice": "humano",
      "probabilities": {
        "ejecutor": 0.04789670120168689,
        "humano": 0.8331990765024323,
        "soporte": 0.07295188488016399,
        "ventas": 0.045952337415717
      },
      "confidence": 0.7775987686699097
    },
    "escalar": {
      "type": "noul",
      "noul": 0.9447087785831556
    }
  },
  "usage": {
    "input_tokens": 1101,
    "output_tokens": 0
  }
}
```

### Formato de las respuestas

- `choice`: `choice` (opción elegida), `confidence` y `probabilities` por opción.
- `score`: `score` (valor continuo 0..n-1), `legend` (diccionario `"índice" -> "etiqueta"`) y
  `probabilities` por nivel. El cliente de `app/jev_client.py` traduce el índice a la etiqueta.
- `noul`: `noul` = **probabilidad de que la respuesta sea `true`** (no hay `confidence`).

`instructions` es **obligatorio** en toda pregunta: si falta, el servidor responde
`400 questions.urgencia: "instructions" must be provided`.

---

## 7. Cuántas capas caben en la GPU

Con el GGUF Q4_K_M (6.27 GiB) en una RTX 3060 de 6 GB no cabe el modelo entero: hacen falta
5864 MiB y hay 5778 MiB libres. Con offload parcial:

| `--n-gpu-layers` | Resultado | VRAM |
|---|---|---|
| 999 (todo) | `cudaMalloc failed: out of memory` (necesita 5864 MiB) | — |
| 30 | `failed to allocate compute pp buffers` (437 MiB) | — |
| 28 | **funciona** | 5763 MiB |
| 26 / 24 / 22 / 20 | funciona | — |
| 0 | funciona (solo CPU) | 0 MiB |

**28 es el máximo** que arranca con esta GPU. El script lo usa por defecto.

---

## 8. En una máquina con más VRAM

Con 8 GB o más de VRAM el modelo entero cabe y la latencia baja todavía más:

```bash
# Compilar con la arquitectura de tu GPU (sm_89 = RTX 4090, sm_120 = RTX 5090…)
CLEF_CUDA_ARCHS=89 scripts/run_clef_local.sh --gpu

# Cargar todo el modelo en la GPU
CLEF_N_GPU_LAYERS=999 scripts/run_clef_local.sh --gpu
```

Notas:

- `CLEF_CUDA_ARCHS` debe ser la capacidad de cálculo de tu GPU (`nvidia-smi --query-gpu=compute_cap`).
- Con `--n-gpu-layers 999` el proceso baja a ~1 GiB de RSS y sube la VRAM a ~6 GiB.
- Si la VRAM no basta, `llama-server` no arranca; baja `--n-gpu-layers` hasta que quepa.
- Con más VRAM también puedes subir `--ctx-size` y `--parallel` para atender más peticiones
  a la vez.
- Una GPU de 24 GB permite además servir **Clef** (27B) en vez de Clef-Flash:
  `llama serve -hf ggml-org/Clef-GGUF`, o `--model` con el GGUF de 27B. Clef-Flash es el
  más rápido y suele bastar para clasificar.

---

## 9. Problemas conocidos

- **Sin GPU la latencia es de 30-50 s** por petición con el esquema del CRM. Sube
  `CLEF_TIMEOUT` a 180 s o usa la build con CUDA.
- **Dos umbrales de escalado distintos**: `CLEF_ESCALATION_PROBABILITY` (0.7) decide si la
  probabilidad `noul` del modelo pide intervención humana, y `ESCALATION_CONFIDENCE` (0.62) es
  el umbral de confianza de la intención en la política de `app/jev.py`. No son intercambiables:
  el barrido de `reports/jev_evaluation_clef.md` mide el segundo, no el primero.
- **El build de CUDA tarda ~25 min** la primera vez (muchas instancias `mmq`/`mmf` por
  arquitectura). Las siguientes son incrementales.
- **La WebUI no se compila** en este commit sin `npm`; esto no afecta a la API. Si se necesita, hay que
  instalar Node y compilar `tools/ui`.
- **El disco `/` no tiene margen**: el modelo vive en `/mnt/vmroot` a través de symlinks en
  `vendor/`. En otra máquina, revisa `df -h` antes de descargar.
- **Ollama 0.34.4 no sirve Clef**: hace falta 0.35.1 o superior, y aun así la vía de Ollama no
  expone `/v1/systemone` con este formato; aquí se usa `llama-server` compilado del PR #29831.
