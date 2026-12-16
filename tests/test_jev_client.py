"""Pruebas del cliente Jev/SystemOne (modelos de decisión tipo Cloudflare Clef)."""
from __future__ import annotations

import httpx
import pytest

from app import jev, jev_client
from app.config import settings
from app.llm_provider import InferenceError


class _Response:
    def __init__(self, payload: dict, status_code: int = 200) -> None:
        self._payload = payload
        self.status_code = status_code

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise httpx.HTTPError(f"HTTP {self.status_code}")

    def json(self) -> dict:
        return self._payload


ANSWERS = {
    "intent": {"choice": "cotizacion", "confidence": 0.91,
                "probabilities": {"cotizacion": 0.91, "consulta_general": 0.09}},
    "category": {"choice": "ventas", "confidence": 0.88, "probabilities": {"ventas": 0.88}},
    "priority": {"score": "media", "confidence": 0.75, "legend": ["baja", "media", "alta"],
                 "probabilities": {"baja": 0.2, "media": 0.75, "alta": 0.05}},
    "tipo_solicitud": {"choice": "venta", "confidence": 0.8, "probabilities": {"venta": 0.8}},
    "agente": {"choice": "ventas", "confidence": 0.9, "probabilities": {"ventas": 0.9}},
    "escalar": {"probability": 0.12, "probabilities": {"true": 0.12, "false": 0.88}},
}


def test_build_request_truncates_long_messages():
    body = jev_client.build_request("x" * (jev_client.MAX_STATE_TEXT + 500), "email", "")
    assert len(body["state"]["mensaje"]) == jev_client.MAX_STATE_TEXT


def test_build_request_uses_typed_questions(monkeypatch):
    body = jev_client.build_request("¿Cuánto cuesta el plan Pro?", "web", "Ana",
                                    [{"sender": "cliente", "text": "hola"}])
    assert body["model"] == settings.clef_model
    assert body["state"]["mensaje"] == "¿Cuánto cuesta el plan Pro?"
    assert body["state"]["canal"] == "web"
    assert body["state"]["cliente"] == "Ana"
    assert body["state"]["historial"] == ["cliente: hola"]
    questions = body["questions"]
    assert questions["intent"]["type"] == "choice"
    assert questions["priority"]["type"] == "score"
    assert questions["escalar"]["type"] == "noul"
    assert "consulta_pedido" in questions["intent"]["criteria"]
    assert questions["priority"]["criteria"] == ["baja", "media", "alta"]


def test_classify_maps_answers(monkeypatch):
    captured: dict = {}

    def fake_post(url: str, **kwargs):
        captured["url"] = url
        captured["json"] = kwargs.get("json")
        return _Response({"model": "clef-flash", "answers": ANSWERS})

    monkeypatch.setattr(httpx, "post", fake_post)
    result = jev_client.classify("¿Cuánto cuesta el plan Pro?", "web", "Ana")
    assert captured["url"] == settings.clef_base_url
    assert result["intent"] == "cotizacion"
    assert result["category"] == "ventas"
    assert result["priority"] == "media"
    assert result["tipo_solicitud"] == "venta"
    assert result["agente_sugerido"] == "ventas"
    assert result["confidence"] == 0.91
    assert result["requiere_autorizacion"] is False
    assert result["source"] == "clef"
    assert result["probabilidad_escalado"] == 0.12


def test_classify_reads_score_legend_index(monkeypatch):
    answers = dict(ANSWERS)
    answers["priority"] = {"score": 2, "legend": ["baja", "media", "alta"], "confidence": 0.7}
    monkeypatch.setattr(httpx, "post", lambda url, **kwargs: _Response({"answers": answers}))
    result = jev_client.classify("urgente", "web")
    assert result["priority"] == "alta"


def test_classify_reads_continuous_score_with_dict_legend(monkeypatch):
    """Formato real del servidor Clef: score continuo y leyenda como diccionario."""
    answers = dict(ANSWERS)
    answers["priority"] = {"type": "score", "score": 1.8643422406953964,
                           "legend": {"0": "baja", "1": "media", "2": "alta"},
                           "probabilities": {"0": 0.026, "1": 0.083, "2": 0.89},
                           "confidence": 0.796}
    monkeypatch.setattr(httpx, "post", lambda url, **kwargs: _Response({"answers": answers}))
    result = jev_client.classify("me han cobrado dos veces", "web")
    assert result["priority"] == "alta"
    assert result["confidence"] == 0.91


def test_classify_reads_noul_field(monkeypatch):
    """El servidor devuelve la probabilidad de 'true' en el campo `noul`."""
    answers = dict(ANSWERS)
    answers["escalar"] = {"type": "noul", "noul": 0.34}
    monkeypatch.setattr(httpx, "post", lambda url, **kwargs: _Response({"answers": answers}))
    result = jev_client.classify("quiero devolver la lámpara", "web")
    assert result["requiere_autorizacion"] is False
    assert result["probabilidad_escalado"] == 0.34


def test_classify_reads_noul_variants(monkeypatch):
    answers = dict(ANSWERS)
    answers["escalar"] = {"probability": 0.9}
    monkeypatch.setattr(httpx, "post", lambda url, **kwargs: _Response({"answers": answers}))
    result = jev_client.classify("quiero hablar con una persona", "web")
    assert result["requiere_autorizacion"] is True
    assert result["probabilidad_escalado"] == 0.9


def test_server_error_raises_inference_error(monkeypatch):
    monkeypatch.setattr(httpx, "post", lambda url, **kwargs: _Response({}, status_code=500))
    monkeypatch.setattr(settings, "clef_timeout", 0.1)
    with pytest.raises(InferenceError):
        jev_client.classify("hola", "web")


def test_client_retries_while_the_model_loads(monkeypatch):
    """El servidor local responde 503 mientras carga el modelo: se reintenta."""
    calls: list[int] = []

    def fake_post(url: str, **kwargs):
        calls.append(1)
        if len(calls) < 3:
            return _Response({"error": "loading"}, status_code=503)
        return _Response({"answers": ANSWERS})

    monkeypatch.setattr(httpx, "post", fake_post)
    monkeypatch.setattr(jev_client.time, "sleep", lambda seconds: None)
    result = jev_client.classify("¿Cuánto cuesta el plan Pro?", "web")
    assert len(calls) == 3
    assert result["intent"] == "cotizacion"


def test_jev_classify_uses_clef_and_extracts_entities(monkeypatch):
    monkeypatch.setattr(settings, "jev_engine", "clef")
    monkeypatch.setattr(httpx, "post", lambda url, **kwargs: _Response({"answers": ANSWERS}))
    result = jev.classify("Mi pedido PED-1042 no llega, mi correo es ana@verdecafe.com", "web")
    assert result["source"] == "clef"
    assert result["intent"] == "cotizacion"
    assert result["entidades"]["codigo_pedido"] == "PED-1042"
    assert result["entidades"]["email"] == "ana@verdecafe.com"
    assert result["escalate"] is False


def test_jev_falls_back_when_clef_is_down(monkeypatch):
    monkeypatch.setattr(settings, "jev_engine", "clef")

    def boom(url: str, **kwargs):
        raise httpx.HTTPError("conexión rechazada")

    monkeypatch.setattr(httpx, "post", boom)
    result = jev.classify("Quiero hablar con un agente humano", "web")
    assert result["source"] == "fallback_heuristico"
    assert result["escalate"] is True
