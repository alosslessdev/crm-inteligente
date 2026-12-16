"""Herramientas de los agentes ejecutores: las que hablan con sistemas externos simulados."""
from __future__ import annotations

from app import agents
from app.db import Conversation, Opportunity, SessionLocal


def _conversacion() -> int:
    from app.db import Contact

    with SessionLocal() as db:
        contact = Contact(name="Cliente Herramientas", channels=["web"])
        db.add(contact)
        db.flush()
        conversation = Conversation(contact_id=contact.id, channel="web", status="abierta")
        db.add(conversation)
        db.commit()
        return conversation.id


def test_consultar_erp_devuelve_datos_simulados_y_deterministas():
    conversation_id = _conversacion()
    with SessionLocal() as db:
        conversation = db.get(Conversation, conversation_id)
        primera = agents.TOOLS["consultar_erp"](db, conversation, {"producto": "Plan Pro"})
        segunda = agents.TOOLS["consultar_erp"](db, conversation, {"producto": "plan pro"})
        assert primera["ok"] is True
        assert primera["data"]["fuente"] == "erp-simulado"
        assert primera["data"]["sku"] == "SKU-PRO"
        assert primera["data"]["precio"] == 29.9
        assert {clave: valor for clave, valor in primera["data"].items() if clave != "producto"} \
            == {clave: valor for clave, valor in segunda["data"].items() if clave != "producto"}


def test_consultar_erp_exige_producto():
    conversation_id = _conversacion()
    with SessionLocal() as db:
        conversation = db.get(Conversation, conversation_id)
        resultado = agents.TOOLS["consultar_erp"](db, conversation, {})
        assert resultado["ok"] is False
        assert resultado["error"] == "producto_requerido"


def test_consultar_envio_simula_el_seguimiento():
    conversation_id = _conversacion()
    with SessionLocal() as db:
        conversation = db.get(Conversation, conversation_id)
        resultado = agents.TOOLS["consultar_envio"](db, conversation, {"codigo": "ENV-77"})
        assert resultado["ok"] is True
        assert resultado["data"]["fuente"] == "transportadora-simulada"
        assert resultado["data"]["estado"] in agents.ESTADOS_ENVIO


def test_generar_pago_devuelve_enlace_simulado():
    conversation_id = _conversacion()
    with SessionLocal() as db:
        conversation = db.get(Conversation, conversation_id)
        resultado = agents.TOOLS["generar_pago"](db, conversation,
                                                  {"concepto": "Factura 2026", "monto": "49.9"})
        assert resultado["ok"] is True
        assert resultado["data"]["fuente"] == "pasarela-simulada"
        assert resultado["data"]["enlace"].startswith("https://pagos.simulado.local/p/")
        assert resultado["data"]["monto"] == 49.9


def test_generar_pago_rechaza_monto_invalido():
    conversation_id = _conversacion()
    with SessionLocal() as db:
        conversation = db.get(Conversation, conversation_id)
        resultado = agents.TOOLS["generar_pago"](db, conversation, {"monto": "0"})
        assert resultado["ok"] is False
        assert resultado["error"] == "monto_requerido"


def test_agente_de_ventas_sincroniza_con_el_pipeline_externo():
    conversation_id = _conversacion()
    with SessionLocal() as db:
        conversation = db.get(Conversation, conversation_id)
        resultado = agents.TOOLS["registrar_oportunidad"](db, conversation, {"nota": "Quiere el plan Pro"})
        db.commit()
        assert resultado["ok"] is True
        assert resultado["data"]["external_id"].startswith("OPP-")

        oportunidad = db.query(Opportunity).filter(
            Opportunity.contact_id == conversation.contact_id).one()
        assert oportunidad.external_id == resultado["data"]["external_id"]


def test_sincronizar_crm_externo_reutiliza_la_oportunidad_existente():
    conversation_id = _conversacion()
    with SessionLocal() as db:
        conversation = db.get(Conversation, conversation_id)
        primera = agents.TOOLS["sincronizar_crm_externo"](db, conversation, {"nota": "Interés"})
        segunda = agents.TOOLS["sincronizar_crm_externo"](db, conversation, {"nota": "Interés"})
        db.commit()
        assert primera["data"]["oportunidad_id"] == segunda["data"]["oportunidad_id"]
        assert primera["data"]["pipeline"] == "externo-simulado"
        assert db.query(Opportunity).filter(
            Opportunity.contact_id == conversation.contact_id).count() == 1


def test_las_herramientas_simuladas_estan_disponibles_para_los_agentes():
    assert "consultar_erp" in agents.AGENT_TOOLS["ejecutor"]
    assert "generar_pago" in agents.AGENT_TOOLS["ejecutor"]
    assert "consultar_envio" in agents.AGENT_TOOLS["ejecutor"]
    assert "sincronizar_crm_externo" in agents.AGENT_TOOLS["ventas"]
    for nombre in ("consultar_erp", "consultar_envio", "generar_pago", "sincronizar_crm_externo"):
        assert nombre in agents.TOOL_SPECS
        assert nombre in agents.TOOLS
