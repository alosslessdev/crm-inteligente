"""Pruebas del módulo de evaluación de JEV.

No usan red: el motor de inferencia se sustituye por un `complete_json` simulado
(monkeypatch de `app.jev.complete_json`) o por el motor determinista `heuristico`.
"""
from __future__ import annotations

import json

import pytest

from app import evaluation, jev
from app.evaluation import evaluate, load_dataset, render_markdown

DATASET_PATH = evaluation.DEFAULT_DATASET


# --------------------------------------------------------------------------- #
# Utilidades de las pruebas
# --------------------------------------------------------------------------- #
def _dataset_item(identifier: str, texto: str, intent: str, escalado: bool = False) -> dict:
    """Construye un caso mínimo y válido para el evaluador."""
    return {
        "id": identifier,
        "texto": texto,
        "canal": "web",
        "intent": intent,
        "category": "general",
        "priority": "media",
        "tipo_solicitud": "consulta",
        "escalado": escalado,
        "notas": "Caso sintético.",
    }


def _fake_classifier(responses: dict[str, dict]):
    """Devuelve una replacement de `complete_json` que responde por texto."""
    def complete_json(system: str, user: str, engine: str | None = None) -> dict:
        for texto, payload in responses.items():
            if texto in user:
                return dict(payload)
        raise AssertionError(f"el simulador no tiene respuesta para: {user[-120:]}")
    return complete_json


# --------------------------------------------------------------------------- #
# El conjunto de datos etiquetado
# --------------------------------------------------------------------------- #
def test_dataset_existe_y_tiene_40_casos():
    assert DATASET_PATH.exists(), "falta el dataset etiquetado de JEV"
    lineas = [linea for linea in DATASET_PATH.read_text(encoding="utf-8").splitlines() if linea.strip()]
    assert len(lineas) == 40


def test_dataset_ids_unicos_y_etiquetas_validas():
    dataset = load_dataset(DATASET_PATH)
    assert len(dataset) == 40
    ids = [caso["id"] for caso in dataset]
    assert len(set(ids)) == 40
    for caso in dataset:
        assert caso["intent"] in jev.INTENTS
        assert caso["category"] in jev.CATEGORIES
        assert caso["priority"] in jev.PRIORITIES
        assert caso["tipo_solicitud"] in jev.REQUEST_TYPES
        assert isinstance(caso["escalado"], bool)
        assert caso["texto"].strip()
        assert caso["notas"].strip()


def test_dataset_cubre_las_diez_intenciones():
    dataset = load_dataset(DATASET_PATH)
    vistas = {caso["intent"] for caso in dataset}
    assert vistas == set(jev.INTENTS), "cada intención debe estar representada"
    conteo = {intent: 0 for intent in jev.INTENTS}
    for caso in dataset:
        conteo[caso["intent"]] += 1
    assert min(conteo.values()) >= 3, "cada intención necesita al menos 3 casos"


def test_dataset_incluye_casos_que_no_escalan_y_casos_que_si():
    dataset = load_dataset(DATASET_PATH)
    assert any(not caso["escalado"] for caso in dataset)
    assert any(caso["escalado"] for caso in dataset)


# --------------------------------------------------------------------------- #
# Carga y validación
# --------------------------------------------------------------------------- #
def test_load_dataset_falla_con_linea_invalida(tmp_path):
    ruta = tmp_path / "roto.jsonl"
    ruta.write_text(json.dumps({"id": "X-1"}, ensure_ascii=False) + "\n", encoding="utf-8")
    with pytest.raises(ValueError, match="faltan campos obligatorios"):
        load_dataset(ruta)


def test_load_dataset_falla_con_etiqueta_fuera_de_lista(tmp_path):
    ruta = tmp_path / "etiqueta.jsonl"
    caso = _dataset_item("X-1", "hola", "consulta_pedido")
    caso["intent"] = "intencion_inexistente"
    ruta.write_text(json.dumps(caso, ensure_ascii=False) + "\n", encoding="utf-8")
    with pytest.raises(ValueError, match="no es válido"):
        load_dataset(ruta)


def test_load_dataset_falla_con_json_mal_formado(tmp_path):
    ruta = tmp_path / "json.jsonl"
    ruta.write_text("{no es json}\n", encoding="utf-8")
    with pytest.raises(ValueError, match="JSON inválido"):
        load_dataset(ruta)


def test_load_dataset_falla_con_id_duplicado(tmp_path):
    ruta = tmp_path / "dup.jsonl"
    caso = _dataset_item("X-1", "hola", "saludo")
    ruta.write_text(
        json.dumps(caso, ensure_ascii=False) + "\n" + json.dumps(caso, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="duplicado"):
        load_dataset(ruta)


# --------------------------------------------------------------------------- #
# Métricas sobre un dataset sintético con predicciones conocidas
# --------------------------------------------------------------------------- #
def test_evaluate_calcula_precision_recall_f1_y_matriz_exactas(monkeypatch):
    respuestas = {
        "caso A correcto": {"intent": "consulta_pedido", "confidence": 0.9, "agente_sugerido": "soporte"},
        "caso A mal clasificado": {"intent": "cotizacion", "confidence": 0.9, "agente_sugerido": "soporte"},
        "caso B correcto": {"intent": "cotizacion", "confidence": 0.9, "agente_sugerido": "soporte"},
        "caso B segundo": {"intent": "cotizacion", "confidence": 0.9, "agente_sugerido": "soporte"},
    }
    monkeypatch.setattr(jev, "complete_json", _fake_classifier(respuestas))

    dataset = [
        _dataset_item("S-1", "caso A correcto", "consulta_pedido"),
        _dataset_item("S-2", "caso A mal clasificado", "consulta_pedido"),
        _dataset_item("S-3", "caso B correcto", "cotizacion"),
        _dataset_item("S-4", "caso B segundo", "cotizacion"),
    ]
    report = evaluate(dataset, engine="opencode")

    assert report["total"] == 4
    assert report["correctos"] == 3
    assert report["accuracy"] == 0.75

    por_intencion = report["por_intencion"]
    pedido = por_intencion["consulta_pedido"]
    assert pedido["soporte"] == 2
    assert pedido["tp"] == 1 and pedido["fp"] == 0 and pedido["fn"] == 1
    assert pedido["precision"] == 1.0
    assert pedido["recall"] == 0.5
    assert pedido["f1"] == pytest.approx(2 / 3, abs=1e-4)

    cotizacion = por_intencion["cotizacion"]
    assert cotizacion["soporte"] == 2
    assert cotizacion["tp"] == 2 and cotizacion["fp"] == 1 and cotizacion["fn"] == 0
    assert cotizacion["precision"] == pytest.approx(2 / 3, abs=1e-4)
    assert cotizacion["recall"] == 1.0
    assert cotizacion["f1"] == pytest.approx(0.8, abs=1e-4)

    matriz = report["matriz_confusion"]
    assert matriz["consulta_pedido"]["consulta_pedido"] == 1
    assert matriz["consulta_pedido"]["cotizacion"] == 1
    assert matriz["cotizacion"]["cotizacion"] == 2
    assert matriz["cotizacion"]["consulta_pedido"] == 0

    assert report["macro_f1"] == pytest.approx((2 / 3 + 0.8) / 2, abs=1e-4)
    assert report["micro_f1"] == pytest.approx(0.75, abs=1e-4)


def test_evaluate_reporta_los_errores(monkeypatch):
    respuestas = {
        "mensaje equivocado": {"intent": "queja", "confidence": 0.9, "agente_sugerido": "soporte"},
    }
    monkeypatch.setattr(jev, "complete_json", _fake_classifier(respuestas))
    dataset = [_dataset_item("E-1", "mensaje equivocado", "saludo")]
    report = evaluate(dataset, engine="opencode")
    assert report["correctos"] == 0
    assert len(report["errores"]) == 1
    error = report["errores"][0]
    assert error["id"] == "E-1"
    assert error["real"] == "saludo"
    assert error["predicho"] == "queja"
    assert error["confianza"] == 0.9


def test_evaluate_marca_el_origen_de_las_predicciones(monkeypatch):
    respuestas = {"hola": {"intent": "saludo", "confidence": 0.9, "agente_sugerido": "soporte"}}
    monkeypatch.setattr(jev, "complete_json", _fake_classifier(respuestas))
    report = evaluate([_dataset_item("O-1", "hola", "saludo")], engine="opencode")
    assert report["fuente"]["motor"] == "opencode"
    assert report["fuente"]["source"] == "opencode"


def test_evaluate_restaura_el_motor_original(monkeypatch):
    respuestas = {"hola": {"intent": "saludo", "confidence": 0.9, "agente_sugerido": "soporte"}}
    monkeypatch.setattr(jev, "complete_json", _fake_classifier(respuestas))
    original = evaluation.settings.jev_engine
    original_explicit = evaluation.settings.agent_engine_explicit
    evaluate([_dataset_item("R-1", "hola", "saludo")], engine="opencode")
    assert evaluation.settings.jev_engine == original
    assert evaluation.settings.agent_engine_explicit == original_explicit


def test_el_motor_forzado_prevalece_sobre_agent_engine(monkeypatch):
    """El motor que se fuerza debe ser el que usa JEV, aunque exista AGENT_ENGINE."""
    respuestas = {"hola": {"intent": "saludo", "confidence": 0.9, "agente_sugerido": "soporte"}}
    monkeypatch.setattr(jev, "complete_json", _fake_classifier(respuestas))
    monkeypatch.setattr(evaluation.settings, "agent_engine_explicit", "openai")
    report = evaluate([_dataset_item("R-2", "hola", "saludo")], engine="opencode")
    assert report["fuente"]["motor"] == "opencode"
    assert evaluation.settings.agent_engine == "openai"


def test_evaluate_rechaza_motor_desconocido():
    with pytest.raises(ValueError, match="motor de inferencia desconocido"):
        evaluate([_dataset_item("M-1", "hola", "saludo")], engine="desconocido")


def test_evaluate_llama_a_jev_una_vez_por_mensaje(monkeypatch):
    """Cada mensaje se clasifica exactamente una vez, con su canal y su nombre."""
    llamadas = []

    def clasificador(texto, channel="web", contact_name="", history=None):
        llamadas.append((texto, channel, contact_name))
        return {
            "intent": "saludo", "category": "general", "priority": "baja",
            "tipo_solicitud": "saludo", "confidence": 0.9, "agente_sugerido": "soporte",
            "requiere_autorizacion": False, "entidades": {}, "razon": "simulado",
            "source": "simulado", "escalate": False,
        }

    monkeypatch.setattr(jev, "classify", clasificador)
    dataset = [
        {**_dataset_item("C-1", "primer mensaje", "saludo"), "canal": "whatsapp", "nombre": "Ana"},
        {**_dataset_item("C-2", "segundo mensaje", "saludo"), "canal": "email"},
    ]
    evaluate(dataset, engine="heuristico")
    assert len(llamadas) == 2
    assert llamadas[0] == ("primer mensaje", "whatsapp", "Ana")
    assert llamadas[1] == ("segundo mensaje", "email", "")


# --------------------------------------------------------------------------- #
# Escalado y barrido de umbrales
# --------------------------------------------------------------------------- #
def test_threshold_sustituye_el_umbral_de_escalado(monkeypatch):
    respuestas = {"mensaje flojo": {"intent": "consulta_general", "confidence": 0.55, "agente_sugerido": "soporte"}}
    monkeypatch.setattr(jev, "complete_json", _fake_classifier(respuestas))
    dataset = [_dataset_item("T-1", "mensaje flojo", "consulta_general", escalado=True)]

    bajo = evaluate(dataset, engine="opencode", threshold=0.50)
    assert bajo["escalado"]["tasa_escalado"] == 0.0
    assert bajo["correctos"] == 0  # la intención acierta pero el escalado no

    alto = evaluate(dataset, engine="opencode", threshold=0.62)
    assert alto["escalado"]["tasa_escalado"] == 1.0
    assert alto["correctos"] == 1


def test_barrido_de_umbrales_es_monotono(monkeypatch):
    """La tasa de escalado crece (o se mantiene) al subir el umbral.

    `escalation_policy` deriva cuando la confianza es MENOR que el umbral, así que
    un umbral más alto deriva más mensajes: la serie es monótona no decreciente.
    """
    respuestas = {
        "dudoso": {"intent": "consulta_general", "confidence": 0.55, "agente_sugerido": "soporte"},
        "firme": {"intent": "consulta_pedido", "confidence": 0.9, "agente_sugerido": "soporte"},
    }
    monkeypatch.setattr(jev, "complete_json", _fake_classifier(respuestas))
    dataset = [
        _dataset_item("U-1", "dudoso", "consulta_general"),
        _dataset_item("U-2", "firme", "consulta_pedido"),
    ]
    report = evaluate(dataset, engine="opencode")

    umbrales = report["umbrales"]
    assert len(umbrales) == 11
    assert umbrales[0]["umbral"] == 0.40
    assert umbrales[-1]["umbral"] == 0.90
    assert [u["umbral"] for u in umbrales] == sorted(u["umbral"] for u in umbrales)

    tasas = [u["tasa_escalado"] for u in umbrales]
    assert all(tasas[i + 1] >= tasas[i] for i in range(len(tasas) - 1)), tasas

    for entrada in umbrales:
        for clave in ("tasa_escalado", "precision_escalado", "recall_escalado", "f1_escalado", "accuracy"):
            assert 0.0 <= entrada[clave] <= 1.0


def test_barrido_sobre_el_dataset_real_con_motor_heuristico():
    dataset = load_dataset(DATASET_PATH)
    report = evaluate(dataset, engine="heuristico")
    tasas = [u["tasa_escalado"] for u in report["umbrales"]]
    assert all(tasas[i + 1] >= tasas[i] for i in range(len(tasas) - 1)), tasas


def test_las_metricas_son_ratios_con_cuatro_decimales():
    dataset = load_dataset(DATASET_PATH)
    report = evaluate(dataset, engine="heuristico")
    for clave in ("accuracy", "macro_f1", "micro_f1"):
        assert 0.0 <= report[clave] <= 1.0
        assert round(report[clave], 4) == report[clave]
    escalado = report["escalado"]
    for clave in ("precision", "recall", "f1", "tasa_escalado"):
        assert 0.0 <= escalado[clave] <= 1.0
    for datos in report["por_intencion"].values():
        for clave in ("precision", "recall", "f1"):
            assert 0.0 <= datos[clave] <= 1.0


def test_intencion_sin_soporte_reporta_ceros():
    """Una intención ausente del dataset no puede producir NaN ni None."""
    dataset = [_dataset_item("Z-1", "hola", "saludo")]
    report = evaluate(dataset, engine="heuristico")
    vacia = report["por_intencion"]["cotizacion"]
    assert vacia["soporte"] == 0
    assert vacia["precision"] == 0.0
    assert vacia["recall"] == 0.0
    assert vacia["f1"] == 0.0


# --------------------------------------------------------------------------- #
# Informe markdown
# --------------------------------------------------------------------------- #
def test_render_markdown_incluye_las_secciones_esperadas():
    dataset = load_dataset(DATASET_PATH)
    report = evaluate(dataset, engine="heuristico")
    markdown = render_markdown(report)
    assert "# Informe de evaluación de JEV" in markdown
    assert "## Resumen" in markdown
    assert "## Métricas por intención" in markdown
    assert "## Matriz de confusión" in markdown
    assert "## Barrido de umbrales" in markdown
    assert "## Errores" in markdown
    assert "| Intención | Soporte |" in markdown
    assert "| Umbral |" in markdown


def test_render_markdown_muestra_los_errores():
    respuestas = {"mensaje equivocado": {"intent": "queja", "confidence": 0.4, "agente_sugerido": "soporte"}}
    monkeypatch = pytest.MonkeyPatch()
    monkeypatch.setattr(jev, "complete_json", _fake_classifier(respuestas))
    try:
        report = evaluate([_dataset_item("E-9", "mensaje equivocado", "saludo")], engine="opencode")
        markdown = render_markdown(report)
    finally:
        monkeypatch.undo()
    assert "E-9" in markdown
    assert "saludo" in markdown
    assert "queja" in markdown


# --------------------------------------------------------------------------- #
# Script de línea de comandos
# --------------------------------------------------------------------------- #
def _ejecutar_cli(*argumentos: str) -> int:
    """Ejecuta el script del evaluador como lo haría el usuario."""
    import importlib.util

    ruta = evaluation.ROOT / "scripts" / "evaluate_jev.py"
    spec = importlib.util.spec_from_file_location("evaluate_jev_cli", ruta)
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo.main(list(argumentos))


def test_cli_escribe_los_dos_informes(tmp_path):
    json_path = tmp_path / "sub" / "informe.json"
    markdown_path = tmp_path / "sub" / "informe.md"
    codigo = _ejecutar_cli(
        "--engine", "heuristico",
        "--dataset", str(DATASET_PATH),
        "--json", str(json_path),
        "--markdown", str(markdown_path),
    )
    assert codigo == 0
    assert json_path.exists() and markdown_path.exists()
    informe = json.loads(json_path.read_text(encoding="utf-8"))
    assert informe["total"] == 40
    assert "Métricas por intención" in markdown_path.read_text(encoding="utf-8")


def test_cli_falla_si_el_dataset_no_existe(tmp_path):
    codigo = _ejecutar_cli(
        "--dataset", str(tmp_path / "no_existe.jsonl"),
        "--json", str(tmp_path / "i.json"),
        "--markdown", str(tmp_path / "i.md"),
    )
    assert codigo == 1


def test_cli_falla_si_el_dataset_esta_vacio(tmp_path):
    vacio = tmp_path / "vacio.jsonl"
    vacio.write_text("", encoding="utf-8")
    codigo = _ejecutar_cli(
        "--dataset", str(vacio),
        "--json", str(tmp_path / "i.json"),
        "--markdown", str(tmp_path / "i.md"),
    )
    assert codigo == 1
