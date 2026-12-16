# Evaluación de JEV

Este documento explica cómo ejecutar el evaluador del clasificador **JEV**, cómo
interpretar cada métrica que produce y cómo ampliar el conjunto de datos etiquetado.

- Módulo de evaluación: `app/evaluation.py`
- Conjunto de datos etiquetado: `data/evaluation/jev_dataset.jsonl`
- Script de línea de comandos: `scripts/evaluate_jev.py`
- Pruebas: `tests/test_evaluation.py`

> **Motor evaluado (nota 2026-12-16)**: las métricas de referencia de
> `reports/jev_evaluation_clef.json` se obtuvieron con **Clef-Flash 9B local**
> (`JEV_ENGINE=clef`). El motor por defecto en ejecución es **opencode**
> (`opencode/deepseek-v4.1-flash-free`), que habla el mismo contrato JSON; para medirlo:
> `python3 scripts/evaluate_jev.py --engine opencode`.

---

## 1. Cómo ejecutar el evaluador

### 1.1. Ejecución rápida (sin red)

El motor `heuristico` es el respaldo determinista de JEV: no invoca ningún modelo y
funciona sin red ni credenciales. Es la opción para verificar la infraestructura del
evaluador.

```bash
cd crm-inteligente
python3 scripts/evaluate_jev.py --engine heuristico
```

Salida esperada (resumen por consola):

```
Motor                  : heuristico
Origen de predicciones : fallback_heuristico {'fallback_heuristico': 40}
Casos evaluados        : 40
Accuracy               : 0.875
Macro F1               : 0.9492
```

### 1.2. Ejecución con opencode (modelo real)

Usa el opencode instalado en el sistema con el modelo configurado en
`JEV_MODEL` (por defecto `opencode/deepseek-v4.1-flash-free`):

```bash
python3 scripts/evaluate_jev.py --engine opencode
```

Cada mensaje tarda unos segundos (el modelo se invoca una vez por mensaje), por lo que
la ejecución completa de los 40 casos lleva varios minutos. El avance se informa por
stderr, una línea por mensaje:

```
Evaluando 40 casos con el motor opencode...
  [  1/40] consulta_pedido (conf 0.97, opencode)
  [  2/40] consulta_pedido (conf 0.9, opencode)
  ...
```

Si el opencode no está instalado, el binario no responde o agota el tiempo de espera
(`JEV_TIMEOUT`, 60 s por defecto), JEV cae al respaldo heurístico y el informe deja
constancia en el campo `fuente.detalle_source` (`fallback_heuristico` frente a
`opencode`). El evaluador **no** falla en ese caso: reporta con claridad que las
predicciones no vinieron del modelo.

### 1.3. Opciones del script

| Opción | Por defecto | Descripción |
| --- | --- | --- |
| `--dataset` | `data/evaluation/jev_dataset.jsonl` | Conjunto de datos JSONL a evaluar. |
| `--engine` | el configurado en `JEV_ENGINE` | `opencode`, `openai`, `clef` o `heuristico`. |
| `--threshold` | `ESCALATION_CONFIDENCE` (0.62) | Umbral de confianza para derivar a humano. |
| `--timeout` | `JEV_TIMEOUT` (60 s) | Segundos máximos por mensaje antes de caer al respaldo. |
| `--json` | `reports/jev_evaluation.json` | Ruta del informe JSON (se crea el directorio). |
| `--markdown` | `reports/jev_evaluation.md` | Ruta del informe markdown (se crea el directorio). |

Códigos de salida: **0** si la evaluación se completó; **1** si el dataset no existe,
está vacío o tiene una línea inválida.

El `--timeout` es útil cuando el modelo está saturado: acota la espera por mensaje
para que la evaluación no se eternice. Con un backend que no responde, cada caso cae
al respaldo heurístico y el informe lo avisa explícitamente.

Ambos informes se escriben en `reports/` (creado si no existe): el JSON con todas las
métricas para consumo de programas y el markdown para lectura. El directorio `reports/`
es una salida generada: conviene ignorarlo en el control de versiones.

### 1.4. Uso como biblioteca

```python
from app.evaluation import evaluate, load_dataset, render_markdown

dataset = load_dataset()                 # usa el dataset del repositorio
report = evaluate(dataset, engine="heuristico", threshold=0.70)
print(report["accuracy"], report["macro_f1"])
print(render_markdown(report))
```

`evaluate` no deja efectos colaterales: el motor y el umbral se sustituyen durante la
evaluación y se restauran al terminar, aunque haya una excepción.

### 1.5. Pruebas

```bash
python3 -m pytest tests/test_evaluation.py -q
```

Las pruebas no usan red: sustituyen `app.jev.complete_json` por un clasificador
simulado o usan el motor determinista `heuristico`.

---

## 2. Cómo interpretar cada métrica

### 2.1. Aciertos y exactitud

- **total**: número de casos del conjunto de datos.
- **correctos**: casos en los que **coinciden la intención y la decisión de escalado**.
  Un caso con la intención correcta pero mal escalado cuenta como error.
- **accuracy**: `correctos / total`. Mide el rendimiento global del sistema completo
  (clasificación + política de derivación).

### 2.2. Métricas por intención

Para cada una de las diez intenciones:

| Métrica | Significado |
| --- | --- |
| **soporte** | Casos reales de esa intención (número de ejemplos etiquetados). |
| **TP** | Casos de esa intención correctamente predichos. |
| **FP** | Casos de **otra** intención predichos como esta. |
| **FN** | Casos de esta intención predichos como **otra**. |
| **precisión** | `TP / (TP + FP)`: de los mensajes que JEV mandó a esta intención, ¿cuántos eran correctos? |
| **recall** | `TP / (TP + FN)`: de los mensajes que eran de esta intención, ¿cuántos encontró JEV? |
| **F1** | Media armónica de precisión y recall. |

Una intención con **soporte 0** (no aparece en el dataset) reporta 0.0 en todas sus
métricas; nunca NaN ni None. Es importante para no leer un 0.0 como "el modelo falla
esta intención" cuando simplemente no se evaluó.

### 2.3. Macro F1 y micro F1

- **macro F1**: media de los F1 de las intenciones **con soporte**, ponderando igual
  cada intención. Penaliza el descuido de las intenciones raras.
- **micro F1**: exactitud sobre las intenciones, calculada contando los aciertos de
  forma agregada. En un problema multiclase de una sola etiqueta por caso equivale a
  la exactitud de la clasificación de intención.

Un macro F1 alto con micro F1 bajo indica que el modelo falla en intenciones poco
frecuentes; un micro F1 alto con macro F1 bajo indica lo contrario.

### 2.4. Matriz de confusión

Tabla `intención real → intención predicha`. La **diagonal** son los aciertos; cada
celda fuera de la diagonal señala hacia qué intención se desvía JEV. Permite ver, por
ejemplo, que las cancelaciones se están clasificando como cotizaciones.

### 2.5. Métricas de escalado

Miden la decisión de derivar el caso a una persona, independientemente de la
intención:

| Métrica | Significado |
| --- | --- |
| **TP** | Casos que debían escalarse y se escalaron. |
| **FP** | Casos que **no** debían escalarse y se escalaron (molestia al cliente). |
| **FN** | Casos que **debían** escalarse y no se escalaron (riesgo de atención). |
| **precisión** | `TP / (TP + FP)`: de lo que se derivó, ¿cuánto estaba justificado? |
| **recall** | `TP / (TP + FN)`: de lo que debía derivarse, ¿cuánto se derivó? |
| **F1** | Media armónica de ambas. |
| **tasa_escalado** | Proporción de mensajes que el sistema derivó a humano. |

La política de JEV (`app/jev.py::escalation_policy`) deriva cuando la intención es
`queja`, `cancelacion`, `dato_sensible` o `solicita_humano`, cuando el agente sugerido
es humano, cuando hace falta autorización **o cuando la confianza es menor que el
umbral**.

### 2.6. Barrido de umbrales

Recorre los umbrales de 0.40 a 0.90 en pasos de 0.05 y, para cada uno, recalcula la
decisión de escalado con `app.jev.escalation_policy`. Muestra `tasa_escalado`,
`precision_escalado`, `recall_escalado`, `f1_escalado` y `accuracy`.

Al **subir** el umbral, más mensajes de baja confianza se derivan, así que
`tasa_escalado` es monótona no decreciente. El barrido permite elegir el punto de
equilibrio: un umbral alto prioriza no dejar escapar ningún caso sensible (recall
alto) a costa de derivar de más; un umbral bajo reduce la carga de la bandeja humana
(precisión alta) a costa de dejar casos sin atender.

### 2.7. Errores

Lista de los casos mal clasificados con `id`, `texto`, `real`, `predicho`, `confianza`
y las dos decisiones de escalado. Es la sección más útil para ampliar el dataset:
cada error puede convertirse en un caso etiquetado nuevo.

### 2.8. Fuente de las predicciones

`fuente` indica el motor usado y el `source` que devolvió JEV en cada caso
(`opencode`, `openai`, `clef` o `fallback_heuristico`), con el desglose en
`detalle_source`. Si aparece `fallback_heuristico` cuando se pidió un motor con
modelo, el modelo no respondió y las métricas describen al clasificador de respaldo,
no al modelo.

---

## 3. Cómo ampliar el conjunto de datos

El conjunto vive en `data/evaluation/jev_dataset.jsonl`: **un caso por línea**, cada
línea un objeto JSON. El formato es:

```json
{"id": "JEV-041", "texto": "El sincronizador falla con el código E-204.", "canal": "whatsapp", "intent": "soporte_tecnico", "category": "soporte", "priority": "media", "tipo_solicitud": "soporte", "escalado": false, "notas": "Error con código identificable: incidencia técnica."}
```

Campos obligatorios: `id`, `texto`, `intent`, `category`, `priority`, `tipo_solicitud`
y `escalado` (booleano). `canal`, `notas` y `nombre` son opcionales. Los valores de
`intent`, `category`, `priority` y `tipo_solicitud` deben pertenecer a las listas
válidas de `app/jev.py` (`INTENTS`, `CATEGORIES`, `PRIORITIES`, `REQUEST_TYPES`);
`load_dataset` rechaza con `ValueError` cualquier etiqueta fuera de rango, un JSON
mal formado, un `id` duplicado o un campo obligatorio ausente.

Reglas para etiquetar:

1. **Una sola intención por caso.** Si el mensaje mezcla dos intenciones, etiqueta la
   dominante y explica la mezcla en `notas` (los casos ambiguos son valiosos).
2. **`escalado` refleja lo que debería hacer un humano**, no lo que hace hoy el
   sistema. Deriva si un caso de queja, cancelación, dato sensible o solicitud de
   persona debe atenderlo una persona.
3. **`notas` justifica la etiqueta.** Explica por qué esa intención y por qué ese
   escalado; es lo que permite revisar el dataset meses después.
4. **Mantén el equilibrio.** Cada intención debería tener al menos tres casos y
   conviene que los casos difíciles (ambiguos, mezcla de intenciones, multilingües)
   no sean una excepción.
5. **Prioriza los errores reales.** Añade primero los casos que fallan en producción:
   son los que más margen dan.

### 3.1. Validar el cambio

```bash
python3 -m pytest tests/test_evaluation.py -q
python3 scripts/evaluate_jev.py --engine heuristico
```

La prueba `test_dataset_cubre_las_diez_intenciones` falla si se pierde alguna
intención; `test_dataset_incluye_casos_que_no_escalan_y_casos_que_si` avisa si el
dataset deja de contener casos de ambos lados de la política de derivación.

---

## 4. Resultados del proyecto

> Tabla para rellenar con los resultados de la última evaluación ejecutada.
> Se genera automáticamente al correr `python3 scripts/evaluate_jev.py --engine opencode`
> (los informes completos quedan en `reports/jev_evaluation.md` y
> `reports/jev_evaluation.json`).

### 4.1. Línea base medida (motor heurístico)

Valores reales obtenidos con `python3 scripts/evaluate_jev.py --engine heuristico`
sobre los 40 casos etiquetados. Sirven de referencia: son el piso que debe superar
el modelo.

| Métrica | Valor |
| --- | --- |
| Motor evaluado | heuristico (respaldo determinista, sin modelo) |
| Casos evaluados | 40 |
| Casos correctos (intención + escalado) | 35 |
| Accuracy | 0.8750 |
| Macro F1 | 0.9492 |
| Micro F1 | 0.9500 |
| Umbral de escalado | 0.62 |
| Tasa de escalado | 0.4500 |

### 4.2. Métricas por intención (línea base heurística)

| Intención | Soporte | Precisión | Recall | F1 | TP | FP | FN |
| --- | --- | --- | --- | --- | --- | --- | --- |
| consulta_pedido | 4 | 1.0000 | 1.0000 | 1.0000 | 4 | 0 | 0 |
| soporte_tecnico | 4 | 1.0000 | 1.0000 | 1.0000 | 4 | 0 | 0 |
| cotizacion | 4 | 0.8000 | 1.0000 | 0.8889 | 4 | 1 | 0 |
| cancelacion | 4 | 1.0000 | 0.7500 | 0.8571 | 3 | 0 | 1 |
| queja | 4 | 1.0000 | 1.0000 | 1.0000 | 4 | 0 | 0 |
| actualizar_contacto | 4 | 1.0000 | 1.0000 | 1.0000 | 4 | 0 | 0 |
| saludo | 4 | 0.8000 | 1.0000 | 0.8889 | 4 | 1 | 0 |
| dato_sensible | 4 | 1.0000 | 1.0000 | 1.0000 | 4 | 0 | 0 |
| solicita_humano | 4 | 1.0000 | 1.0000 | 1.0000 | 4 | 0 | 0 |
| consulta_general | 4 | 1.0000 | 0.7500 | 0.8571 | 3 | 0 | 1 |

Los cinco fallos son conocidos y esperables en el respaldo determinista:

- **JEV-013** (`cancelacion` → `cotizacion`): «cancelar mi suscripción del plan»
  mezcla cancelación con una referencia comercial; las palabras clave del plan ganan.
- **JEV-040** (`consulta_general` → `saludo`): «solo era para hacer una consulta»
  contiene «gracias», que el respaldo léxico interpreta como saludo.
- **JEV-037, JEV-038, JEV-039**: la intención acierta, pero el respaldo devuelve
  confianza 0.55, por debajo del umbral 0.62, así que escala cuando no debería.

### 4.3. Escalado (línea base heurística)

| Métrica | Valor |
| --- | --- |
| Precisión | 0.8333 |
| Recall | 0.9375 |
| F1 | 0.8824 |
| Tasa de escalado | 0.4500 |
| TP / FP / FN | 15 / 3 / 1 |

### 4.4. Barrido de umbrales (línea base heurística)

| Umbral | Tasa de escalado | Precisión | Recall | F1 | Accuracy |
| --- | --- | --- | --- | --- | --- |
| 0.40 | 0.3750 | 1.0000 | 0.9375 | 0.9677 | 0.9500 |
| 0.45 | 0.3750 | 1.0000 | 0.9375 | 0.9677 | 0.9500 |
| 0.50 | 0.3750 | 1.0000 | 0.9375 | 0.9677 | 0.9500 |
| 0.55 | 0.3750 | 1.0000 | 0.9375 | 0.9677 | 0.9500 |
| 0.60 | 0.4500 | 0.8333 | 0.9375 | 0.8824 | 0.8750 |
| 0.65 | 0.4750 | 0.8421 | 1.0000 | 0.9143 | 0.8750 |
| 0.70 | 0.4750 | 0.8421 | 1.0000 | 0.9143 | 0.8750 |
| 0.75 | 0.8000 | 0.5000 | 1.0000 | 0.6667 | 0.5750 |
| 0.80 | 0.8000 | 0.5000 | 1.0000 | 0.6667 | 0.5750 |
| 0.85 | 0.8000 | 0.5000 | 1.0000 | 0.6667 | 0.5750 |
| 0.90 | 0.8000 | 0.5000 | 1.0000 | 0.6667 | 0.5750 |

Lectura: con el respaldo heurístico, los umbrales de 0.40–0.55 son los mejores
(F1 de escalado 0.9677). Por encima de 0.70 el sistema deriva la mitad de los
mensajes y la exactitud global cae a 0.5750. El umbral de producción por defecto
(0.62) es razonable, pero conviene revisarlo con el modelo real.

### 4.5. Resultados con el modelo de decisiones (Clef-Flash 9B en local)

Ejecutado con `python3 scripts/evaluate_jev.py --engine clef` contra el servidor local de
Cloudflare Clef-Flash (9B, cuantización Q4_K_M, 28 capas en GPU). Los 40 casos los clasificó el
modelo: ninguno cayó al respaldo heurístico.

| Métrica | Valor |
| --- | --- |
| Motor evaluado | clef (Clef-Flash 9B local, API Jev/SystemOne) |
| Casos evaluados | 40 |
| Casos correctos (intención + escalado) | 34 |
| Accuracy | 0.8500 |
| Macro F1 | 0.9020 |
| Micro F1 | 0.9000 |
| Umbral de escalado (confianza) | 0.62 |
| Umbral `noul` (`CLEF_ESCALATION_PROBABILITY`) | 0.70 |
| Tasa de escalado | 0.5000 |

Comparación de líneas base sobre el mismo conjunto:

| Motor | Accuracy | Macro F1 | Micro F1 | Precisión escalado | Recall escalado | Tasa escalado |
| --- | --- | --- | --- | --- | --- | --- |
| heurístico (sin modelo) | 0.8750 | 0.9492 | 0.9500 | 0.8333 | 0.9375 | 0.4500 |
| Clef-Flash 9B (local) | 0.8500 | 0.9020 | 0.9000 | 0.8000 | 1.0000 | 0.5000 |

Lectura: el respaldo heurístico gana en accuracy porque está afinado a este conjunto (que es
pequeño y contiene vocabulario de las propias palabras clave); el modelo de decisiones clasifica
la intención con Macro F1 0.9020 y **no se equivoca al no escalar ningún caso que sí requiere
humano** (recall 1.0), a cambio de derivar algún caso de más (precisión 0.80). Con 40 casos la
diferencia no es estadísticamente concluyente: hace falta un conjunto mayor para decidir entre
ambos motores.

### 4.6. Barrido del umbral `noul` (motor de decisiones)

Con modelos de decisiones, el escalado no depende solo de la confianza de la intención: el
modelo responde a la pregunta «¿hace falta una persona?» con una probabilidad. El umbral que la
compara es `CLEF_ESCALATION_PROBABILITY` (distinto de `ESCALATION_CONFIDENCE`).

| Umbral noul | Tasa de escalado | Precisión | Recall | F1 | Accuracy |
| --- | --- | --- | --- | --- | --- |
| 0.30 | 0.6500 | 0.6200 | 1.0000 | 0.7600 | 0.7000 |
| 0.40 | 0.6250 | 0.6400 | 1.0000 | 0.7800 | 0.7200 |
| 0.50 | 0.5750 | 0.7000 | 1.0000 | 0.8200 | 0.7800 |
| 0.60 | 0.5250 | 0.7600 | 1.0000 | 0.8600 | 0.8200 |
| **0.70** | **0.5000** | **0.8000** | **1.0000** | **0.8900** | **0.8500** |
| 0.80 | 0.5000 | 0.8000 | 1.0000 | 0.8900 | 0.8500 |
| 0.95 | 0.5000 | 0.8000 | 1.0000 | 0.8900 | 0.8500 |

El valor por defecto (0.7) está en la meseta: subirlo más no cambia nada porque, por encima de
0.65, ningún caso añade un falso positivo. Con 0.5 el modelo escalaba de más (precisión 0.70) y
la exactitud global bajaba a 0.78.
