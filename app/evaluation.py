"""Evaluación del clasificador JEV sobre un conjunto de datos etiquetado.

El módulo permite:

* cargar y validar un dataset JSONL etiquetado a mano (``load_dataset``);
* medir la calidad de JEV (accuracy, precisión, recall y F1 por intención);
* medir la política de escalado y su sensibilidad al umbral de confianza;
* generar un informe legible en markdown (``render_markdown``).

Los casos etiquetados son la referencia: la predicción se considera correcta
sólo cuando coinciden la intención y la decisión de escalado.
"""
from __future__ import annotations

import json
from collections import Counter
from contextlib import contextmanager
from pathlib import Path
from typing import Callable, Iterator

from . import jev
from .config import settings
from .jev import CATEGORIES, INTENTS, PRIORITIES, REQUEST_TYPES

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DATASET = ROOT / "data" / "evaluation" / "jev_dataset.jsonl"

#: Campos que todo caso del dataset debe traer.
REQUIRED_FIELDS = ("id", "texto", "intent", "category", "priority", "tipo_solicitud", "escalado")
#: Campos opcionales (si están presentes se validan su tipo).
OPTIONAL_FIELDS = ("canal", "notas", "nombre")

#: Motores de inferencia admitidos por el evaluador.
ENGINES = ("opencode", "openai", "clef", "heuristico")
#: Motores que invocan un modelo; si fallan, JEV cae al respaldo heurístico.
MODEL_ENGINES = ("opencode", "openai", "clef")

#: Barrido de umbrales de confianza para el escalado.
THRESHOLD_MIN = 0.40
THRESHOLD_MAX = 0.90
THRESHOLD_STEP = 0.05


# --------------------------------------------------------------------------- #
# Utilidades
# --------------------------------------------------------------------------- #
def default_dataset_path() -> Path:
    """Ruta del dataset etiquetado que vive en el repositorio."""
    return DEFAULT_DATASET


def _round(value: float) -> float:
    """Redondea a 4 decimales."""
    return round(float(value), 4)


def _safe_div(numerator: float, denominator: float) -> float:
    """División segura: sin denominador la métrica es 0.0 (nunca NaN ni None)."""
    if not denominator:
        return 0.0
    return numerator / denominator


def _binary_metrics(tp: int, fp: int, fn: int) -> dict[str, float]:
    """Métricas binarias (precisión, recall y F1) a partir de tp/fp/fn."""
    precision = _safe_div(tp, tp + fp)
    recall = _safe_div(tp, tp + fn)
    f1 = _safe_div(2 * precision * recall, precision + recall)
    return {"precision": _round(precision), "recall": _round(recall), "f1": _round(f1)}


@contextmanager
def _engine_context(engine: str | None) -> Iterator[str]:
    """Fuerza el motor de inferencia y restaura el valor original al salir.

    Se anula también `agent_engine_explicit` para que el motor forzado sea el
    que realmente usa JEV, aunque el entorno defina `AGENT_ENGINE`.
    """
    original = settings.jev_engine
    original_explicit = settings.agent_engine_explicit
    if engine is not None:
        if engine not in ENGINES:
            raise ValueError(f"motor de inferencia desconocido: {engine!r} (válidos: {', '.join(ENGINES)})")
        settings.jev_engine = engine
        settings.agent_engine_explicit = ""
    try:
        yield settings.jev_engine
    finally:
        settings.jev_engine = original
        settings.agent_engine_explicit = original_explicit


@contextmanager
def _threshold_context(threshold: float | None) -> Iterator[float]:
    """Sustituye temporalmente el umbral de confianza de escalado."""
    original = settings.escalation_confidence
    if threshold is not None:
        settings.escalation_confidence = float(threshold)
    try:
        yield settings.escalation_confidence
    finally:
        settings.escalation_confidence = original


def _threshold_sweep() -> list[float]:
    """Umbrales del barrido: de 0.40 a 0.90 en pasos de 0.05."""
    values: list[float] = []
    steps = int(round((THRESHOLD_MAX - THRESHOLD_MIN) / THRESHOLD_STEP))
    for step in range(steps + 1):
        values.append(round(THRESHOLD_MIN + step * THRESHOLD_STEP, 2))
    return values


# --------------------------------------------------------------------------- #
# Carga del dataset
# --------------------------------------------------------------------------- #
def load_dataset(path: str | Path | None = None) -> list[dict]:
    """Lee el dataset JSONL etiquetado y valida cada caso.

    Devuelve la lista de casos. Lanza ``FileNotFoundError`` si el archivo no
    existe y ``ValueError`` con un mensaje explícito si alguna línea está
    mal formada, le faltan campos obligatorios o trae una etiqueta fuera de las
    listas válidas de :mod:`app.jev`.
    """
    target = Path(path) if path is not None else DEFAULT_DATASET
    if not target.exists():
        raise FileNotFoundError(f"no existe el conjunto de datos: {target}")
    raw = target.read_text(encoding="utf-8")
    items: list[dict] = []
    seen: set[str] = set()
    for number, line in enumerate(raw.splitlines(), start=1):
        if not line.strip():
            continue
        try:
            data = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ValueError(
                f"línea {number} de {target.name}: JSON inválido ({exc.msg} en la posición {exc.pos})"
            ) from exc
        if not isinstance(data, dict):
            raise ValueError(f"línea {number} de {target.name}: se esperaba un objeto JSON")
        missing = [field for field in REQUIRED_FIELDS if field not in data]
        if missing:
            raise ValueError(
                f"línea {number} de {target.name}: faltan campos obligatorios: {', '.join(missing)}"
            )
        _validate_labels(data, number, target)
        identifier = str(data["id"])
        if identifier in seen:
            raise ValueError(f"línea {number} de {target.name}: id duplicado {identifier!r}")
        seen.add(identifier)
        if not str(data["texto"]).strip():
            raise ValueError(f"línea {number} de {target.name}: el campo 'texto' está vacío")
        for field in OPTIONAL_FIELDS:
            if field in data and not isinstance(data[field], str):
                raise ValueError(
                    f"línea {number} de {target.name}: el campo {field!r} debe ser texto"
                )
        items.append(data)
    return items


def _validate_labels(data: dict, number: int, target: Path) -> None:
    """Valida que las etiquetas pertenezcan a las listas válidas de JEV."""
    checks = (
        ("intent", INTENTS),
        ("category", CATEGORIES),
        ("priority", PRIORITIES),
        ("tipo_solicitud", REQUEST_TYPES),
    )
    for field, valid in checks:
        value = data[field]
        if value not in valid:
            raise ValueError(
                f"línea {number} de {target.name}: {field}={value!r} no es válido "
                f"(valores permitidos: {', '.join(valid)})"
            )
    if not isinstance(data["escalado"], bool):
        raise ValueError(
            f"línea {number} de {target.name}: 'escalado' debe ser booleano, "
            f"recibí {type(data['escalado']).__name__}"
        )


# --------------------------------------------------------------------------- #
# Predicción
# --------------------------------------------------------------------------- #
def _classify_item(item: dict) -> dict:
    """Clasifica un caso del dataset con JEV."""
    texto = str(item.get("texto", ""))
    canal = item.get("canal", "web")
    nombre = item.get("nombre", "")
    try:
        result = jev.classify(texto, channel=canal, contact_name=nombre)
    except Exception as exc:  # pragma: no cover - red de seguridad
        result = {
            "intent": "consulta_general",
            "category": "general",
            "priority": "media",
            "tipo_solicitud": "consulta",
            "confidence": 0.0,
            "agente_sugerido": "soporte",
            "requiere_autorizacion": False,
            "entidades": {},
            "razon": f"error al clasificar: {exc}",
            "escalate": False,
            "source": "error",
        }
    return result


def _predict_escalations(predictions: list[dict], threshold: float) -> list[bool]:
    """Recalcula el escalado de cada predicción con un umbral dado."""
    with _threshold_context(threshold):
        return [bool(jev.escalation_policy(pred)) for pred in predictions]


# --------------------------------------------------------------------------- #
# Evaluación
# --------------------------------------------------------------------------- #
def evaluate(
    dataset: list[dict],
    engine: str | None = None,
    threshold: float | None = None,
    progreso: Callable[[int, int, dict], None] | None = None,
) -> dict:
    """Evalúa JEV sobre ``dataset``.

    ``engine`` fuerza el motor de inferencia (se restaura al terminar) y
    ``threshold`` sustituye ``settings.escalation_confidence`` recalculando el
    escalado con :func:`app.jev.escalation_policy`.

    ``progreso`` es opcional: si se indica, se invoca tras cada mensaje con
    ``(indice, total, prediccion)`` para poder informar del avance.

    Devuelve un diccionario con el resumen, la matriz de confusión, las
    métricas por intención, las métricas de escalado, el barrido de umbrales,
    los errores y el origen de las predicciones.
    """
    items = list(dataset)
    total = len(items)
    with _engine_context(engine) as motor:
        predictions = []
        for indice, item in enumerate(items, start=1):
            prediccion = _classify_item(item)
            predictions.append(prediccion)
            if progreso is not None:
                progreso(indice, total, prediccion)
        base_threshold = settings.escalation_confidence if threshold is None else float(threshold)
        predicted_escalations = _predict_escalations(predictions, base_threshold)
        sweep = _build_sweep(predictions, items, predicted_escalations, base_threshold)
        noul_sweep = _build_noul_sweep(predictions, items)

    real_intents = [str(item.get("intent", "consulta_general")) for item in items]
    predicted_intents = [str(pred["intent"]) for pred in predictions]
    real_escalations = [bool(item.get("escalado", False)) for item in items]
    confidences = [float(pred.get("confidence", 0.0)) for pred in predictions]

    correctos = sum(
        1
        for real_intent, pred_intent, real_esc, pred_esc in zip(
            real_intents, predicted_intents, real_escalations, predicted_escalations
        )
        if real_intent == pred_intent and real_esc == pred_esc
    )

    confusion = _confusion_matrix(real_intents, predicted_intents)
    por_intencion = _per_intent_metrics(real_intents, predicted_intents)

    macro = [m["f1"] for m in por_intencion.values() if m["soporte"] > 0]
    macro_f1 = _safe_div(sum(macro), len(macro))
    intent_hits = sum(1 for real, pred in zip(real_intents, predicted_intents) if real == pred)
    micro_f1 = _safe_div(intent_hits, total)

    esc_tp = sum(1 for r, p in zip(real_escalations, predicted_escalations) if r and p)
    esc_fp = sum(1 for r, p in zip(real_escalations, predicted_escalations) if not r and p)
    esc_fn = sum(1 for r, p in zip(real_escalations, predicted_escalations) if r and not p)
    escalated = _binary_metrics(esc_tp, esc_fp, esc_fn)

    errors = []
    for item, pred, real_esc, pred_esc, confidence in zip(
        items, predictions, real_escalations, predicted_escalations, confidences
    ):
        real_intent = str(item.get("intent", "consulta_general"))
        pred_intent = str(pred["intent"])
        if real_intent == pred_intent and real_esc == pred_esc:
            continue
        errors.append({
            "id": item.get("id"),
            "texto": item.get("texto"),
            "real": real_intent,
            "predicho": pred_intent,
            "confianza": _round(confidence),
            "escalado_real": real_esc,
            "escalado_predicho": pred_esc,
        })

    sources = Counter(str(pred.get("source", "desconocido")) for pred in predictions)
    detalle = dict(sorted(sources.items(), key=lambda par: (-par[1], par[0])))
    if not detalle:
        principal = "desconocido"
    elif len(detalle) == 1:
        principal = next(iter(detalle))
    else:
        principal = "mixto"

    return {
        "total": total,
        "correctos": correctos,
        "accuracy": _round(_safe_div(correctos, total)),
        "macro_f1": _round(macro_f1),
        "micro_f1": _round(micro_f1),
        "matriz_confusion": confusion,
        "por_intencion": por_intencion,
        "escalado": {
            **escalated,
            "tp": esc_tp,
            "fp": esc_fp,
            "fn": esc_fn,
            "tasa_escalado": _round(_safe_div(sum(1 for p in predicted_escalations if p), total)),
        },
        "umbrales": sweep,
        "umbrales_escalado_noul": noul_sweep,
        "errores": errors,
        "fuente": {
            "motor": motor,
            "modelo": settings.jev_model,
            "source": principal,
            "detalle_source": detalle,
        },
        "umbral": _round(base_threshold),
    }


def _confusion_matrix(real_intents: list[str], predicted_intents: list[str]) -> dict[str, dict[str, int]]:
    """Matriz de confusión real -> predicha, con todas las intenciones conocidas."""
    matrix: dict[str, dict[str, int]] = {
        intent: {other: 0 for other in INTENTS} for intent in INTENTS
    }
    for real, predicted in zip(real_intents, predicted_intents):
        if real not in matrix:
            matrix[real] = {other: 0 for other in INTENTS}
        matrix[real][predicted] = matrix[real].get(predicted, 0) + 1
    return matrix


def _per_intent_metrics(real_intents: list[str], predicted_intents: list[str]) -> dict[str, dict]:
    """Soporte, precisión, recall y F1 de cada intención."""
    metrics: dict[str, dict] = {}
    for intent in INTENTS:
        tp = sum(1 for r, p in zip(real_intents, predicted_intents) if r == intent and p == intent)
        fp = sum(1 for r, p in zip(real_intents, predicted_intents) if r != intent and p == intent)
        fn = sum(1 for r, p in zip(real_intents, predicted_intents) if r == intent and p != intent)
        soporte = tp + fn
        binary = _binary_metrics(tp, fp, fn)
        metrics[intent] = {
            "soporte": soporte,
            "precision": binary["precision"],
            "recall": binary["recall"],
            "f1": binary["f1"],
            "tp": tp,
            "fp": fp,
            "fn": fn,
        }
    return metrics


def _build_noul_sweep(predictions: list[dict], items: list[dict]) -> list[dict]:
    """Barrido del umbral de probabilidad `noul` (modelos de decisiones como Clef).

    Solo tiene sentido si el clasificador devuelve `probabilidad_escalado`, es decir, si el
    motor es un modelo de decisiones. Con otros motores devuelve una lista vacía.
    """
    if not any(pred.get("probabilidad_escalado") is not None for pred in predictions):
        return []
    total = len(items)
    real_intents = [str(item.get("intent", "consulta_general")) for item in items]
    predicted_intents = [str(pred["intent"]) for pred in predictions]
    real_escalations = [bool(item.get("escalado", False)) for item in items]
    sweep: list[dict] = []
    for threshold in [round(0.30 + 0.05 * index, 2) for index in range(14)]:
        predicted = [
            bool(jev.escalation_policy(pred, clef_probability_threshold=threshold))
            for pred in predictions
        ]
        tp = sum(1 for r, p in zip(real_escalations, predicted) if r and p)
        fp = sum(1 for r, p in zip(real_escalations, predicted) if not r and p)
        fn = sum(1 for r, p in zip(real_escalations, predicted) if r and not p)
        binary = _binary_metrics(tp, fp, fn)
        correctos = sum(
            1
            for ri, pi, re_, pe in zip(real_intents, predicted_intents, real_escalations, predicted)
            if ri == pi and re_ == pe
        )
        sweep.append({
            "umbral": _round(threshold),
            "tasa_escalado": _round(_safe_div(sum(1 for p in predicted if p), total)),
            "precision_escalado": binary["precision"],
            "recall_escalado": binary["recall"],
            "f1_escalado": binary["f1"],
            "accuracy": _round(_safe_div(correctos, total)),
        })
    return sweep


def _build_sweep(
    predictions: list[dict],
    items: list[dict],
    baseline_escalations: list[bool],
    baseline_threshold: float,
) -> list[dict]:
    """Barrido de umbrales: tasa de escalado y calidad de la decisión."""
    total = len(items)
    real_intents = [str(item.get("intent", "consulta_general")) for item in items]
    predicted_intents = [str(pred["intent"]) for pred in predictions]
    real_escalations = [bool(item.get("escalado", False)) for item in items]
    sweep: list[dict] = []
    for threshold in _threshold_sweep():
        if abs(threshold - baseline_threshold) < 1e-9:
            predicted = baseline_escalations
        else:
            predicted = _predict_escalations(predictions, threshold)
        tp = sum(1 for r, p in zip(real_escalations, predicted) if r and p)
        fp = sum(1 for r, p in zip(real_escalations, predicted) if not r and p)
        fn = sum(1 for r, p in zip(real_escalations, predicted) if r and not p)
        binary = _binary_metrics(tp, fp, fn)
        correctos = sum(
            1
            for ri, pi, re_, pe in zip(real_intents, predicted_intents, real_escalations, predicted)
            if ri == pi and re_ == pe
        )
        sweep.append({
            "umbral": _round(threshold),
            "tasa_escalado": _round(_safe_div(sum(1 for p in predicted if p), total)),
            "precision_escalado": binary["precision"],
            "recall_escalado": binary["recall"],
            "f1_escalado": binary["f1"],
            "accuracy": _round(_safe_div(correctos, total)),
        })
    return sweep


# --------------------------------------------------------------------------- #
# Informe
# --------------------------------------------------------------------------- #
def _fmt(value: float) -> str:
    """Formatea un ratio con 4 decimales."""
    return f"{float(value):.4f}"


def _table(headers: list[str], rows: list[list[str]]) -> str:
    """Construye una tabla markdown simple."""
    lines = ["| " + " | ".join(headers) + " |",
             "| " + " | ".join("---" for _ in headers) + " |"]
    lines.extend("| " + " | ".join(row) + " |" for row in rows)
    return "\n".join(lines)


def render_markdown(report: dict) -> str:
    """Genera el informe en markdown a partir del diccionario de evaluación."""
    fuente = report.get("fuente") or {}
    escalado = report.get("escalado") or {}
    por_intencion = report.get("por_intencion") or {}
    confusion = report.get("matriz_confusion") or {}
    sweep = report.get("umbrales") or []
    errors = report.get("errores") or []

    parts: list[str] = []
    parts.append("# Informe de evaluación de JEV\n")
    parts.append("## Resumen\n")
    parts.append(_table(
        ["Métrica", "Valor"],
        [
            ["Motor", str(fuente.get("motor", "desconocido"))],
            ["Origen de las predicciones", str(fuente.get("source", "desconocido"))],
            ["Modelo", str(fuente.get("modelo", "-"))],
            ["Casos evaluados", str(report.get("total", 0))],
            ["Casos correctos (intención + escalado)", str(report.get("correctos", 0))],
            ["Accuracy", _fmt(report.get("accuracy", 0.0))],
            ["Macro F1", _fmt(report.get("macro_f1", 0.0))],
            ["Micro F1", _fmt(report.get("micro_f1", 0.0))],
            ["Umbral de escalado aplicado", _fmt(report.get("umbral", 0.0))],
            ["Tasa de escalado", _fmt(escalado.get("tasa_escalado", 0.0))],
        ],
    ))

    parts.append("\n## Métricas por intención\n")
    rows = []
    for intent, data in por_intencion.items():
        rows.append([
            intent,
            str(data.get("soporte", 0)),
            _fmt(data.get("precision", 0.0)),
            _fmt(data.get("recall", 0.0)),
            _fmt(data.get("f1", 0.0)),
            str(data.get("tp", 0)),
            str(data.get("fp", 0)),
            str(data.get("fn", 0)),
        ])
    parts.append(_table(
        ["Intención", "Soporte", "Precisión", "Recall", "F1", "TP", "FP", "FN"], rows
    ))

    parts.append("\n## Matriz de confusión\n")
    headers = ["Real \\ Predicha"] + list(INTENTS)
    rows = []
    for real, counts in confusion.items():
        rows.append([real] + [str(counts.get(intent, 0)) for intent in INTENTS])
    parts.append(_table(headers, rows))

    parts.append("\n## Escalado\n")
    parts.append(_table(
        ["Métrica", "Valor"],
        [
            ["Precisión", _fmt(escalado.get("precision", 0.0))],
            ["Recall", _fmt(escalado.get("recall", 0.0))],
            ["F1", _fmt(escalado.get("f1", 0.0))],
            ["TP", str(escalado.get("tp", 0))],
            ["FP", str(escalado.get("fp", 0))],
            ["FN", str(escalado.get("fn", 0))],
            ["Tasa de escalado", _fmt(escalado.get("tasa_escalado", 0.0))],
        ],
    ))

    parts.append("\n## Barrido de umbrales\n")
    rows = []
    for entry in sweep:
        rows.append([
            _fmt(entry.get("umbral", 0.0)),
            _fmt(entry.get("tasa_escalado", 0.0)),
            _fmt(entry.get("precision_escalado", 0.0)),
            _fmt(entry.get("recall_escalado", 0.0)),
            _fmt(entry.get("f1_escalado", 0.0)),
            _fmt(entry.get("accuracy", 0.0)),
        ])
    parts.append(_table(
        ["Umbral", "Tasa escalado", "Precisión", "Recall", "F1", "Accuracy"], rows
    ))

    noul_sweep = report.get("umbrales_escalado_noul") or []
    if noul_sweep:
        parts.append("\n## Barrido del umbral de probabilidad `noul` (modelos de decisiones)\n")
        parts.append(
            "Es el umbral que compara la probabilidad de «¿hace falta una persona?» con "
            "`CLEF_ESCALATION_PROBABILITY`; es distinto del umbral de confianza anterior.\n"
        )
        rows = []
        for entry in noul_sweep:
            rows.append([
                _fmt(entry.get("umbral", 0.0)),
                _fmt(entry.get("tasa_escalado", 0.0)),
                _fmt(entry.get("precision_escalado", 0.0)),
                _fmt(entry.get("recall_escalado", 0.0)),
                _fmt(entry.get("f1_escalado", 0.0)),
                _fmt(entry.get("accuracy", 0.0)),
            ])
        parts.append(_table(
            ["Umbral noul", "Tasa escalado", "Precisión", "Recall", "F1", "Accuracy"], rows
        ))

    parts.append(f"\n## Errores ({len(errors)})\n")
    if errors:
        rows = []
        for error in errors:
            rows.append([
                str(error.get("id", "")),
                str(error.get("texto", "")).replace("|", "/").replace("\n", " "),
                str(error.get("real", "")),
                str(error.get("predicho", "")),
                _fmt(error.get("confianza", 0.0)),
                str(error.get("escalado_real", "")),
                str(error.get("escalado_predicho", "")),
            ])
        parts.append(_table(
            ["ID", "Texto", "Real", "Predicho", "Confianza", "Escalado real", "Escalado predicho"],
            rows,
        ))
    else:
        parts.append("Sin errores: todos los casos coinciden en intención y escalado.")

    return "\n".join(parts).rstrip() + "\n"
