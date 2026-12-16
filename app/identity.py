"""Resolución de identidad del cliente: un mismo cliente escribe por varios canales.

El CRM centraliza las comunicaciones, así que la misma persona puede escribir primero por
el chat web (correo) y después por WhatsApp o Gmail. Este módulo decide si un mensaje
pertenece a un contacto ya conocido o si debe abrir uno nuevo, usando los "customer
details" disponibles: correo, WhatsApp, teléfono, empresa y nombre.

Reglas (deliberadamente conservadoras para no fusionar clientes distintos):
1. Identificador exacto (correo, WhatsApp o teléfono) → ese contacto, sin dudar.
2. Identificador con formato distinto (p. ej. teléfono con o sin prefijo) → mismo contacto.
3. Sin identificador compartido, se busca por nombre normalizado: si hay **una sola** ficha
   con ese nombre y ningún dato entra en conflicto, se reutiliza (es el caso típico: el
   cliente escribió por web y ahora escribe por WhatsApp).
4. Si varios clientes comparten nombre, no se fusiona: es preferible duplicar que mezclar
   dos fichas que solo coinciden en el nombre.

La decisión queda registrada en el contacto (`identity_confidence`, `identity_details`)
para poder auditar por qué se unieron dos fichas.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

from sqlalchemy.orm import Session

from .db import Contact

# Títulos y tratamientos que no aportan a identificar a una persona.
NAME_NOISE = {"sr", "sra", "srta", "don", "dona", "lic", "ing", "dr", "mts", "prof"}
MIN_NAME_TOKENS = 2
PHONE_TAIL_DIGITS = 8


@dataclass
class IdentityMatch:
    """Resultado de resolver la identidad de un cliente."""

    contact: Contact
    mode: str  # identificador|detalles|nuevo
    confidence: float = 0.0
    reasons: list[str] = field(default_factory=list)

    @property
    def merged(self) -> bool:
        return self.mode == "detalles"

    def as_dict(self) -> dict:
        return {
            "contact_id": self.contact.id,
            "modo": self.mode,
            "confianza": round(self.confidence, 3),
            "motivos": list(self.reasons),
        }


def normalize_name(name: str) -> str:
    """Normaliza un nombre: sin tildes, sin títulos, tokens ordenados."""
    text = unicodedata.normalize("NFKD", str(name or ""))
    text = "".join(character for character in text if not unicodedata.combining(character))
    tokens = [token for token in re.split(r"[^\w]+", text.lower()) if token]
    tokens = [token for token in tokens if token not in NAME_NOISE]
    if len(tokens) < MIN_NAME_TOKENS:
        return ""
    return " ".join(sorted(tokens))


def digits(value: str) -> str:
    return re.sub(r"\D", "", str(value or ""))


def phone_tail(value: str) -> str:
    return digits(value)[-PHONE_TAIL_DIGITS:]


def _clean_email(value: str) -> str:
    return str(value or "").strip().lower()


def _same_phone(left: str, right: str) -> bool:
    left_digits, right_digits = digits(left), digits(right)
    if not left_digits or not right_digits:
        return False
    if left_digits == right_digits:
        return True
    return len(left_digits) >= PHONE_TAIL_DIGITS and len(right_digits) >= PHONE_TAIL_DIGITS \
        and left_digits[-PHONE_TAIL_DIGITS:] == right_digits[-PHONE_TAIL_DIGITS:]


def _conflicting(payload: dict, candidate: Contact) -> str | None:
    """Devuelve el campo que impide unir dos fichas distintas, si lo hay."""
    email = _clean_email(payload.get("email"))
    if email and candidate.email and _clean_email(candidate.email) != email:
        return "email"
    if (payload.get("whatsapp") and candidate.whatsapp
            and digits(payload["whatsapp"]) != digits(candidate.whatsapp)):
        return "whatsapp"
    if (payload.get("phone") and candidate.phone
            and not _same_phone(payload["phone"], candidate.phone)):
        return "telefono"
    return None


def _score(payload: dict, candidate: Contact) -> tuple[float, list[str]]:
    """Puntúa un candidato por los detalles del cliente."""
    score = 0.0
    reasons: list[str] = []
    name = normalize_name(str(payload.get("name") or ""))
    if name and name == normalize_name(candidate.name):
        score += 0.5
        reasons.append("mismo nombre")
    company = str(payload.get("company") or "").strip().lower()
    if company and candidate.company and company == candidate.company.strip().lower():
        score += 0.3
        reasons.append("misma empresa")
    email = _clean_email(payload.get("email"))
    if email and candidate.email and email == _clean_email(candidate.email):
        score += 0.4
        reasons.append("mismo correo")
    if (payload.get("whatsapp") and candidate.whatsapp
            and digits(payload["whatsapp"]) == digits(candidate.whatsapp)):
        score += 0.4
        reasons.append("mismo WhatsApp")
    if (payload.get("phone") and candidate.phone
            and _same_phone(payload["phone"], candidate.phone)):
        score += 0.4
        reasons.append("mismo teléfono")
    return score, reasons


def _new_contact(db: Session, payload: dict) -> Contact:
    """Crea la ficha de un cliente que el CRM todavía no conocía."""
    contact = Contact(
        name=str(payload.get("name") or "Cliente"),
        company=str(payload.get("company") or ""),
        email=_clean_email(payload.get("email")),
        phone=digits(payload.get("phone")),
        whatsapp=digits(payload.get("whatsapp")),
        channels=[str(payload.get("channel") or "web")], tags=["contacto-nuevo"],
    )
    db.add(contact)
    db.flush()
    return contact


def resolve(db: Session, payload: dict) -> IdentityMatch:
    """Resuelve el contacto de un mensaje entrante a partir de sus detalles."""
    email = _clean_email(payload.get("email"))
    whatsapp = digits(payload.get("whatsapp"))
    phone = digits(payload.get("phone"))

    # 1) Identificador exacto.
    contact = None
    reasons: list[str] = []
    if email:
        contact = db.query(Contact).filter(Contact.email == email).first()
        if contact is not None:
            reasons.append("mismo correo")
    if contact is None and whatsapp:
        contact = db.query(Contact).filter(Contact.whatsapp == whatsapp).first()
        if contact is not None:
            reasons.append("mismo WhatsApp")
    if contact is None and phone:
        contact = db.query(Contact).filter(Contact.phone == phone).first()
        if contact is not None:
            reasons.append("mismo teléfono")
    if contact is not None:
        return IdentityMatch(contact=contact, mode="identificador", confidence=1.0, reasons=reasons)

    # 2) Identificadores con formato distinto (mismo teléfono con prefijo distinto).
    if phone:
        by_phone = [candidate for candidate in db.query(Contact).filter(Contact.phone != "").all()
                    if _same_phone(phone, candidate.phone)]
        if len(by_phone) == 1:
            candidate = by_phone[0]
            if _conflicting(payload, candidate) is None:
                return IdentityMatch(contact=candidate, mode="identificador", confidence=0.9,
                                     reasons=["mismo teléfono (formato distinto)"])

    # 3) Detalles del cliente: mismo nombre normalizado y sin identificadores en conflicto.
    name = normalize_name(str(payload.get("name") or ""))
    if name:
        homonimos = [candidate for candidate in db.query(Contact).all()
                     if candidate.name and normalize_name(candidate.name) == name]
        if len(homonimos) == 1:
            candidate = homonimos[0]
            if _conflicting(payload, candidate) is None:
                score, candidate_reasons = _score(payload, candidate)
                return IdentityMatch(contact=candidate, mode="detalles",
                                     confidence=min(score, 0.95),
                                     reasons=candidate_reasons or ["mismo nombre"])
        elif len(homonimos) > 1:
            # Varias fichas comparten el nombre: es ambiguo, mejor no fusionar.
            return IdentityMatch(contact=_new_contact(db, payload), mode="nuevo",
                                 confidence=0.0, reasons=["nombre ambiguo: no se fusiona"])

    # 4) Cliente nuevo.
    return IdentityMatch(contact=_new_contact(db, payload), mode="nuevo", confidence=0.0,
                          reasons=["cliente nuevo"])


def merge_details(db: Session, contact: Contact, payload: dict, match: IdentityMatch) -> Contact:
    """Completa los datos del contacto ya conocido con los del mensaje entrante."""
    channel = str(payload.get("channel") or "web")
    if payload.get("email") and not contact.email:
        contact.email = _clean_email(payload["email"])
    if payload.get("whatsapp") and not contact.whatsapp:
        contact.whatsapp = digits(payload["whatsapp"])
    if payload.get("phone") and not contact.phone:
        contact.phone = digits(payload["phone"])
    if payload.get("company") and not contact.company:
        contact.company = str(payload["company"])
    channels = list(contact.channels or [])
    if channel not in channels:
        channels.append(channel)
    contact.channels = channels
    contact.identity_confidence = match.confidence
    details = list(contact.identity_details or [])
    details.append({"modo": match.mode, "confianza": round(match.confidence, 3),
                     "motivos": match.reasons, "canal": channel})
    contact.identity_details = details[-10:]
    db.flush()
    return contact
