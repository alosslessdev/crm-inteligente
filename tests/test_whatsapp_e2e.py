"""Prueba de integración: WhatsApp real de la sesión del usuario a la del CRM.

Solo corre con `CRM_INFRA=1` (PostgreSQL, Redis y las dos sesiones Baileys levantadas):
  - `wa-bridge` (8091): sesión del CRM, envía las respuestas.
  - `wa-bridge-user` (8092): sesión del usuario simulado.
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import httpx
import pytest

ROOT = Path(__file__).resolve().parent.parent
BRIDGE_CRM = os.getenv("WA_BRIDGE_URL", "http://127.0.0.1:8091")
BRIDGE_USER = os.getenv("WA_BRIDGE_USER_URL", "http://127.0.0.1:8092")

pytestmark = pytest.mark.skipif(
    os.getenv("CRM_INFRA") != "1",
    reason="requiere CRM_INFRA=1 y las sesiones Baileys del CRM y del usuario",
)


def _bridge_online(url: str) -> bool:
    try:
        return httpx.get(f"{url}/health", timeout=5).json().get("connected") is True
    except Exception:
        return False


def test_whatsapp_user_to_crm_end_to_end():
    if not _bridge_online(BRIDGE_CRM) or not _bridge_online(BRIDGE_USER):
        pytest.skip("las sesiones Baileys no están conectadas")
    result = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "check_whatsapp_e2e.py"), "--timeout", "90"],
        capture_output=True, text=True, cwd=ROOT, env=os.environ, timeout=180,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "Prueba superada" in result.stdout
