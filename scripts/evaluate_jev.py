#!/usr/bin/env python3
"""Evaluador de JEV: mide la calidad del clasificador sobre el dataset etiquetado.

Uso típico::

    python3 scripts/evaluate_jev.py --engine heuristico
    python3 scripts/evaluate_jev.py --engine opencode --threshold 0.70

Devuelve 0 si la evaluación se pudo realizar y 1 si el dataset no existe o está vacío.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.config import settings  # noqa: E402
from app.evaluation import (  # noqa: E402
    DEFAULT_DATASET,
    ENGINES,
    MODEL_ENGINES,
    evaluate,
    load_dataset,
    render_markdown,
)


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="evaluate_jev.py",
        description="Evalúa el clasificador JEV sobre el conjunto de datos etiquetado.",
    )
    parser.add_argument(
        "--dataset",
        default=str(DEFAULT_DATASET),
        help=f"Ruta del dataset JSONL (por defecto: {DEFAULT_DATASET})",
    )
    parser.add_argument(
        "--engine",
        choices=list(ENGINES),
        default=None,
        help="Motor de inferencia a usar (por defecto el configurado en JEV_ENGINE)",
    )
    parser.add_argument(
        "--threshold",
        type=float,
        default=None,
        help="Umbral de confianza para el escalado (por defecto ESCALATION_CONFIDENCE)",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=None,
        help="Segundos máximos por mensaje (por defecto JEV_TIMEOUT, 60 s)",
    )
    parser.add_argument(
        "--json",
        default=str(ROOT / "reports" / "jev_evaluation.json"),
        help="Ruta del informe JSON (por defecto: reports/jev_evaluation.json)",
    )
    parser.add_argument(
        "--markdown",
        default=str(ROOT / "reports" / "jev_evaluation.md"),
        help="Ruta del informe markdown (por defecto: reports/jev_evaluation.md)",
    )
    return parser.parse_args(argv)


def _print_summary(report: dict) -> None:
    """Imprime el resumen por consola."""
    fuente = report.get("fuente", {})
    escalado = report.get("escalado", {})
    print("=" * 72)
    print("Evaluación de JEV")
    print("=" * 72)
    print(f"Motor                  : {fuente.get('motor')}")
    print(f"Origen de predicciones : {fuente.get('source')} {fuente.get('detalle_source') or ''}")
    print(f"Umbral de escalado     : {report.get('umbral')}")
    print(f"Casos evaluados        : {report.get('total')}")
    print(f"Casos correctos        : {report.get('correctos')}")
    print(f"Accuracy               : {report.get('accuracy')}")
    print(f"Macro F1               : {report.get('macro_f1')}")
    print(f"Micro F1               : {report.get('micro_f1')}")
    print(f"Precisión escalado     : {escalado.get('precision')}")
    print(f"Recall escalado        : {escalado.get('recall')}")
    print(f"F1 escalado            : {escalado.get('f1')}")
    print(f"Tasa de escalado       : {escalado.get('tasa_escalado')}")

    detalle = fuente.get("detalle_source") or {}
    respaldo = detalle.get("fallback_heuristico", 0)
    motor = str(fuente.get("motor", ""))
    if respaldo and motor in MODEL_ENGINES:
        total = report.get("total", 0)
        print()
        if respaldo == total:
            print(f"AVISO: el motor {motor} no respondió; los {total} casos se evaluaron con "
                  "el respaldo heurístico de JEV.")
            print("       Las métricas describen al clasificador determinista, no al modelo.")
        else:
            print(f"AVISO: {respaldo} de {total} casos se evaluaron con el respaldo heurístico "
                  "porque el modelo no respondió.")

    print("\nMétricas por intención")
    print(f"{'intención':<22}{'sop':>5}{'prec':>9}{'rec':>9}{'f1':>9}")
    for intent, data in report.get("por_intencion", {}).items():
        print(f"{intent:<22}{data['soporte']:>5}{data['precision']:>9}{data['recall']:>9}{data['f1']:>9}")

    print("\nMatriz de confusión (real -> predicha)")
    confusion = report.get("matriz_confusion", {})
    intents = list(confusion.keys())
    header = "".join(f"{name[:9]:>11}" for name in intents)
    etiqueta = "real\\pred"
    print(f"{etiqueta:<20}{header}")
    for real, counts in confusion.items():
        row = "".join(f"{counts.get(other, 0):>11}" for other in intents)
        print(f"{real:<20}{row}")

    errors = report.get("errores", [])
    print(f"\nErrores ({len(errors)})")
    if not errors:
        print("  Ninguno: todos los casos coinciden en intención y escalado.")
    for error in errors:
        print(f"  [{error['id']}] {error['real']} -> {error['predicho']} "
              f"(conf {error['confianza']}, escalado {error['escalado_real']} -> {error['escalado_predicho']})")
        print(f"      {error['texto']}")
    print()


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    dataset_path = Path(args.dataset)
    if not dataset_path.exists():
        print(f"Error: no existe el dataset {dataset_path}", file=sys.stderr)
        return 1
    try:
        dataset = load_dataset(dataset_path)
    except ValueError as exc:
        print(f"Error: dataset inválido -> {exc}", file=sys.stderr)
        return 1
    if not dataset:
        print(f"Error: el dataset {dataset_path} está vacío", file=sys.stderr)
        return 1

    def progreso(indice: int, total: int, prediccion: dict) -> None:
        print(f"  [{indice:>3}/{total}] {prediccion.get('intent', '?')} "
              f"(conf {prediccion.get('confidence', 0)}, {prediccion.get('source', '?')})",
              file=sys.stderr, flush=True)

    print(f"Evaluando {len(dataset)} casos con el motor {args.engine or 'configurado'}...", file=sys.stderr)
    original_timeout = settings.jev_timeout
    original_clef_timeout = settings.clef_timeout
    if args.timeout is not None:
        settings.jev_timeout = float(args.timeout)
        settings.clef_timeout = float(args.timeout)
    try:
        report = evaluate(dataset, engine=args.engine, threshold=args.threshold, progreso=progreso)
    except Exception as exc:
        print(f"Error: la evaluación falló -> {exc}", file=sys.stderr)
        return 1
    finally:
        settings.jev_timeout = original_timeout
        settings.clef_timeout = original_clef_timeout

    _print_summary(report)

    json_path = Path(args.json)
    markdown_path = Path(args.markdown)
    json_path.parent.mkdir(parents=True, exist_ok=True)
    markdown_path.parent.mkdir(parents=True, exist_ok=True)
    json_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    markdown_path.write_text(render_markdown(report), encoding="utf-8")
    print(f"Informe JSON     : {json_path}")
    print(f"Informe markdown : {markdown_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
