"""Proveedor de inferencia unificado para JEV y los agentes.

Motores:
- ``opencode``  (por defecto): CLI headless de opencode con el modelo configurado.
- ``openai``    : cualquier API compatible con OpenAI (Ollama, vLLM, OpenAI…).
- ``heuristico``: sin modelo; el llamador usa su respaldo determinístico.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import httpx

from .config import settings


class InferenceError(RuntimeError):
    """El motor de inferencia no pudo producir una respuesta utilizable."""


def extract_json(text: str) -> dict:
    """Extrae el primer objeto JSON balanceado, tolerando vallas de código y texto extra."""
    candidate = text.strip()
    fence = re.search(r"```(?:json)?\s*(.+?)```", candidate, re.S)
    if fence:
        candidate = fence.group(1)
    start = candidate.find("{")
    while start != -1:
        depth = 0
        in_string = False
        escaped = False
        for index in range(start, len(candidate)):
            char = candidate[index]
            if in_string:
                if escaped:
                    escaped = False
                elif char == "\\":
                    escaped = True
                elif char == '"':
                    in_string = False
                continue
            if char == '"':
                in_string = True
            elif char == "{":
                depth += 1
            elif char == "}":
                depth -= 1
                if depth == 0:
                    try:
                        return json.loads(candidate[start:index + 1])
                    except json.JSONDecodeError:
                        break
        start = candidate.find("{", start + 1)
    raise InferenceError(f"no se encontró JSON en la respuesta del modelo: {text[:200]}")


def _opencode_complete(system: str, user: str) -> str:
    binary = shutil.which(settings.opencode_bin) or settings.opencode_bin
    workdir = Path(settings.opencode_workdir)
    workdir.mkdir(parents=True, exist_ok=True)
    prompt = f"{system}\n\n{user}"
    try:
        process = subprocess.run(
            [binary, "run", "--pure", "-m", settings.jev_model, "--format", "json", prompt],
            capture_output=True, text=True, timeout=settings.jev_timeout, cwd=str(workdir),
        )
    except FileNotFoundError as exc:
        raise InferenceError(f"opencode no está instalado: {exc}") from exc
    except subprocess.TimeoutExpired as exc:
        raise InferenceError(f"opencode excedió {settings.jev_timeout}s") from exc
    if process.returncode != 0:
        raise InferenceError(f"opencode falló ({process.returncode}): {process.stderr[-300:]}")

    chunks: list[str] = []
    for line in process.stdout.splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if event.get("type") == "text":
            text = (event.get("part") or {}).get("text")
            if text:
                chunks.append(text)
    if not chunks:
        raise InferenceError("opencode no devolvió texto")
    return "\n".join(chunks)


def _is_ollama(base: str) -> bool:
    """Detecta Ollama: sus modelos de razonamiento (qwen3) devuelven el texto en `reasoning`."""
    if not base:
        return False
    override = os.getenv("LLM_THINK")
    if override is not None:
        return override.strip().lower() in {"0", "false", "no"}
    try:
        response = httpx.get(f"{base.rsplit('/v1', 1)[0]}/api/tags", timeout=1.5)
        return response.status_code == 200
    except Exception:
        return False


def _openai_complete(system: str, user: str) -> str:
    if not settings.llm_base_url:
        raise InferenceError("LLM_BASE_URL no configurado")
    body: dict = {
        "model": settings.llm_model,
        "temperature": 0,
        "response_format": {"type": "json_object"},
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
    }
    if _is_ollama(settings.llm_base_url):
        # En Ollama los modelos de razonamiento se activan con "think": false para que la
        # respuesta llegue en `content` y no en `reasoning`.
        body["think"] = False
    response = httpx.post(
        f"{settings.llm_base_url}/chat/completions",
        headers={"Authorization": f"Bearer {settings.llm_api_key}", "Content-Type": "application/json"},
        json=body,
        timeout=settings.llm_timeout,
    )
    response.raise_for_status()
    return response.json()["choices"][0]["message"]["content"]


def complete(system: str, user: str, engine: str | None = None) -> str:
    engine = engine or settings.agent_engine
    if engine == "opencode":
        return _opencode_complete(system, user)
    if engine == "openai":
        return _openai_complete(system, user)
    raise InferenceError(f"motor de inferencia deshabilitado: {engine}")


def complete_json(system: str, user: str, engine: str | None = None) -> dict:
    return extract_json(complete(system, user, engine=engine))


def engine_status() -> dict:
    model = settings.clef_model if settings.jev_engine == "clef" else settings.jev_model
    return {
        "motor": settings.jev_engine,
        "modelo": model,
        "agente": settings.agent_engine,
        "disponible": settings.jev_engine != "opencode" or bool(shutil.which(settings.opencode_bin)),
        "clef": {"url": settings.clef_base_url, "modelo": settings.clef_model},
    }
