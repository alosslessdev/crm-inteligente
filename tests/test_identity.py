"""Resolución de identidad: un cliente que escribe por varios canales es un solo contacto.

Los nombres usados aquí no coinciden con los clientes de la semilla para que las pruebas
no dependan del homónimo sembrado.
"""
from __future__ import annotations

from app import identity
from app.db import Contact, SessionLocal
from app.main import find_or_create_contact


def _contact(**fields) -> Contact:
    with SessionLocal() as db:
        contact = Contact(name=fields.pop("name", "Cliente"), channels=["web"], **fields)
        db.add(contact)
        db.commit()
        return contact


def test_mismo_correo_reutiliza_el_contacto():
    created = _contact(name="Elena Vidal", email="elena@example.com")
    with SessionLocal() as db:
        resolved = find_or_create_contact(db, {
            "name": "Elena Vidal", "email": "ELENA@example.com", "channel": "whatsapp",
            "whatsapp": "50763140010"})
        db.commit()
        assert resolved.id == created.id
        assert "whatsapp" in (resolved.channels or [])


def test_mismo_whatsapp_reutiliza_el_contacto_creado_por_web():
    created = _contact(name="Nico Lara", whatsapp="50763140011")
    with SessionLocal() as db:
        resolved = find_or_create_contact(db, {
            "name": "Nico Lara", "whatsapp": "50763140011", "channel": "email"})
        db.commit()
        assert resolved.id == created.id
        assert "email" in (resolved.channels or [])


def test_detalles_del_cliente_unen_el_contacto_entre_canales():
    created = _contact(name="Rocío Alcántara", email="rocio@example.com", company="Acme")
    with SessionLocal() as db:
        match = identity.resolve(db, {
            "name": "Rocío Alcántara", "whatsapp": "50763140012", "channel": "whatsapp"})
        db.commit()
        assert match.mode == "detalles"
        assert match.contact.id == created.id
        assert match.confidence >= 0.5
        assert "mismo nombre" in match.reasons

        merged = find_or_create_contact(db, {
            "name": "Rocío Alcántara", "whatsapp": "50763140012", "channel": "whatsapp"})
        db.commit()
        assert merged.id == created.id
        assert merged.whatsapp == "50763140012"
        assert "whatsapp" in (merged.channels or [])
        assert merged.identity_confidence is not None


def test_nombre_distinto_crea_un_cliente_nuevo():
    _contact(name="Héctor Mora", email="hector@example.com")
    with SessionLocal() as db:
        resolved = find_or_create_contact(db, {
            "name": "Paula Nieto", "whatsapp": "50763140013", "channel": "whatsapp"})
        db.commit()
        assert resolved.name == "Paula Nieto"
        assert resolved.email == ""


def test_nombre_ambiguo_no_se_fusiona():
    _contact(name="Irene Vidal", email="irene.vidal@example.com")
    _contact(name="Irene Vidal", email="i.vidal@otraempresa.com")
    with SessionLocal() as db:
        match = identity.resolve(db, {"name": "Irene Vidal", "whatsapp": "50763140014"})
        db.commit()
        assert match.mode == "nuevo"


def test_correo_distinto_impide_la_fusion():
    _contact(name="Julián Sáez", email="julian@example.com")
    with SessionLocal() as db:
        match = identity.resolve(db, {"name": "Julián Sáez", "email": "otro@example.com",
                                      "whatsapp": "50763140015"})
        db.commit()
        assert match.mode == "nuevo"


def test_telefono_con_prefijo_distinto_es_el_mismo_contacto():
    created = _contact(name="Mateo Rivas", phone="63140303")
    with SessionLocal() as db:
        match = identity.resolve(db, {"name": "Mateo Rivas", "phone": "+34 631 40 30 3"})
        db.commit()
        assert match.mode == "identificador"
        assert match.contact.id == created.id
