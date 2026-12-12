# Evaluación de JEV

Este documento explica cómo ejecutar el evaluador del clasificador **JEV**, cómo
interpretar cada métrica que produce y cómo ampliar el conjunto de datos etiquetado.

- Módulo de evaluación: `app/evaluation.py`
- Conjunto de datos etiquetado: `data/evaluation/jev_dataset.jsonl`
- Script de línea de comandos: `scripts/evaluate_jev.py`
- Pruebas: `tests/test_evaluation.py`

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
| `--engine` | el configurado en `JEV_ENGINE` | `opencode`, `openai` o `heuristico`. |
| `--threshold` | `ESCALATION_CONFIDENCE` (0.62) | Umbral de confianza para derivar a humano. |
| `--json` | `reports/jev_evaluation.json` | Ruta del informe JSON (se crea el directorio). |
| `--markdown` | `reports/jev_evaluation.md` | Ruta del informe markdown (se crea el directorio). |

Códigos de salida: **0** si la evaluación se completó; **1** si el dataset no existe,
está vacío o tiene una línea inválida.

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
(`opencode`, `openai` o `fallback_heuristico`), con el desglose en `detalle_source`.
Si aparece `fallback_heuristico` cuando se pidió `opencode`, el modelo no respondió y
las métricas describen al clasificador de respaldo, no al modelo.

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

### 4.1. Resumen global

| Métrica | Valor |
| --- | --- |
| Motor evaluado | _pendiente_ |
| Casos evaluados | _pendiente_ |
| Casos correctos (intención + escalado) | _pendiente_ |
| Accuracy | _pendiente_ |
| Macro F1 | _pendiente_ |
| Micro F1 | _pendiente_ |
| Umbral de escalado | _pendiente_ |

### 4.2. Métricas por intención

| Intención | Soporte | Precisión | Recall | F1 | TP | FP | FN |
| --- | --- | --- | --- | --- | --- | --- | --- |
| consulta_pedido | _pendiente_ | _pendiente_ | _pendiente_ | _pendiente_ | _pendiente_ | _pendiente_ | _pendiente_ |
| soporte_tecnico | _pendiente_ | _pendiente_ | _pendiente_ | _pendiente_ | _pendiente_ | _pendiente_ | _pendiente_ |
| cotizacion | _pendiente_ | _pendiente_ | _pendiente_ | _pendiente_ | _pendiente_ | _pendiente_ | _pendiente_ |
| cancelacion | _pendiente_ | _pendiente_ | _pendiente_ | _pendiente_ | _pendiente_ | _pendiente_ | _pendiente_ |
| queja | _pendiente_ | _pendiente_ | _pendiente_ | _pendiente_ | _pendiente_ | _pendiente_ | _pendiente_ |
| actualizar_contacto | _pendiente_ | _pendiente_ | _pendiente_ | _pendiente_ | _pendiente_ | _pendiente_ | _pendiente_ |
| saludo | _pendiente_ | _pendiente_ | _pendiente_ | _pendiente_ | _pendiente_ | _pendiente_ | _pendiente_ |
| dato_sensible | _pendiente_ | _pendiente_ | _pendiente_ | _pendiente_ | _pendiente_ | _pendiente_ | _pendiente_ |
| solicita_humano | _pendiente_ | _pendiente_ | _pendiente_ | _pendiente_ | _pendiente_ | _pendiente_ | _pendiente_ |
| consulta_general | _pendiente_ | _pendiente_ | _pendiente_ | _pendiente_ | _pendiente_ | _pendiente_ | _pendiente_ |

### 4.3. Escalado

| Métrica | Valor |
| --- | --- |
| Precisión | _pendiente_ |
| Recall | _pendiente_ |
| F1 | _pendiente_ |
| Tasa de escalado | _pendiente_ |
| TP / FP / FN | _pendiente_ |

### 4.4. Barrido de umbrales

| Umbral | Tasa de escalado | Precisión | Recall | F1 | Accuracy |
| --- | --- | --- | --- | --- | --- |
| 0.40 | _pendiente_ | _pendiente_ | _pendiente_ | _pendiente_ | _pendiente_ |
| 0.45 | _pendiente_ | _pendiente_ | _pendiente_ | _pendiente_ | _pendiente_ |
| 0.50 | _pendiente_ | _pendiente_ | _pendiente_ | _pendiente_ | _pendiente_ |
| 0.55 | _pendiente_ | _pendiente_ | _pendiente_ | _pendiente_ | _pendiente_ |
| 0.60 | _pendiente_ | _pendiente_ | _pendiente_ | _pendiente_ | _pendiente_ |
| 0.65 | _pendiente_ | _pendiente_ | _pendiente_ | _pendiente_ | _pendiente_ |
| 0.70 | _pendiente_ | _pendiente_ | _pendiente_ | _pendiente_ | _pendiente_ |
| 0.75 | _pendiente_ | _pendiente_ | _pendiente_ | _pendiente_ | _pendiente_ |
| 0.80 | _pendiente_ | _pendiente_ | _pendiente_ | _pendiente_ | _pendiente_ |
| 0.85 | _pendiente_ | _pendiente_ | _pendiente_ | _pendiente_ | _pendiente_ |
| 0.90 | _pendiente_ | _pendiente_ | _pendiente_ | _pendiente_ | _pendiente_ |
