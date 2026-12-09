"""Difusión de mensajes en tiempo real por conversación (una instancia de proceso)."""
from __future__ import annotations

from collections import defaultdict

from fastapi import WebSocket


class ConnectionManager:
    def __init__(self) -> None:
        self.active: dict[int, list[WebSocket]] = defaultdict(list)

    async def connect(self, conversation_id: int, websocket: WebSocket) -> None:
        await websocket.accept()
        self.active[conversation_id].append(websocket)

    def disconnect(self, conversation_id: int, websocket: WebSocket) -> None:
        sockets = self.active.get(conversation_id, [])
        if websocket in sockets:
            sockets.remove(websocket)
        if not sockets:
            self.active.pop(conversation_id, None)

    async def publish(self, conversation_id: int, payload: dict) -> None:
        for websocket in list(self.active.get(conversation_id, [])):
            try:
                await websocket.send_json(payload)
            except Exception:
                self.disconnect(conversation_id, websocket)


manager = ConnectionManager()
