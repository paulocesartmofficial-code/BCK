"""Sincronização em tempo real entre administradores.

Toda alteração grava uma linha em change_events (na mesma transação dos dados). Um laço leve
(1 consulta por segundo pela chave primária) repassa os eventos novos a todos os WebSockets
conectados. Clientes que perderam conexão chamam GET /api/sync/changes?since=<último id> ao
reconectar, então nenhum evento se perde — e o PostgreSQL continua sendo a única fonte da verdade.
"""
import asyncio
import json
import logging
import uuid

import jwt
from fastapi import APIRouter, Depends, WebSocket, WebSocketDisconnect
from sqlalchemy import func, select

from ..core import AuthContext, get_admin, now_utc
from ..db import SessionLocal
from ..models import ChangeEvent, DeviceSession, User
from ..security import decode_token

log = logging.getLogger("bck.sync")
router = APIRouter(prefix="/api/sync", tags=["sincronização"])


class Hub:
    def __init__(self) -> None:
        self.clients: dict[WebSocket, int] = {}
        self.last_id = 0
        self.task: asyncio.Task | None = None

    async def broadcast(self, payload: dict) -> None:
        msg = json.dumps(payload, default=str)
        dead = []
        for ws in list(self.clients):
            try:
                await ws.send_text(msg)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self.clients.pop(ws, None)

    def _fetch(self) -> list[dict]:
        with SessionLocal() as db:
            if self.last_id == 0:
                self.last_id = db.scalar(select(func.coalesce(func.max(ChangeEvent.id), 0))) or 0
                return []
            rows = db.scalars(select(ChangeEvent).where(ChangeEvent.id > self.last_id).order_by(ChangeEvent.id).limit(500)).all()
            names = {u.id: (u.nickname or u.full_name) for u in db.scalars(select(User))}
            out = []
            for r in rows:
                self.last_id = r.id
                out.append({"id": r.id, "entity": r.entity_type, "entity_id": r.entity_id, "action": r.action, "by": names.get(r.user_id), "by_id": r.user_id, "at": r.created_at})
            return out

    async def run(self) -> None:
        delay = 1.0
        while True:
            try:
                events = await asyncio.to_thread(self._fetch)
                if events and self.clients:
                    await self.broadcast({"type": "changes", "events": events, "last_id": self.last_id})
                delay = 1.0
                await asyncio.sleep(1.0)
            except asyncio.CancelledError:
                raise
            except Exception as e:  # banco fora do ar: tenta de novo com espera progressiva (máx. 30 s)
                log.warning("sync: falha ao ler eventos (%s); nova tentativa em %.0fs", e, delay)
                await asyncio.sleep(delay)
                delay = min(delay * 2, 30.0)


hub = Hub()


@router.get("/changes")
def changes(since: int = 0, ctx: AuthContext = Depends(get_admin)):
    with SessionLocal() as db:
        last = db.scalar(select(func.coalesce(func.max(ChangeEvent.id), 0)))
        if since <= 0:
            return {"last_id": last, "events": [], "reset": True}
        rows = db.scalars(select(ChangeEvent).where(ChangeEvent.id > since).order_by(ChangeEvent.id).limit(1000)).all()
        too_many = len(rows) == 1000
        return {
            "last_id": rows[-1].id if rows else last,
            "reset": too_many,  # muitas mudanças: o app deve simplesmente recarregar tudo
            "events": [{"id": r.id, "entity": r.entity_type, "entity_id": r.entity_id, "action": r.action, "by_id": r.user_id, "at": r.created_at} for r in rows],
            "server_time": now_utc(),
        }


def _auth_ws(token: str) -> int | None:
    try:
        payload = decode_token(token, "access")
    except jwt.InvalidTokenError:
        return None
    with SessionLocal() as db:
        sess = db.get(DeviceSession, uuid.UUID(payload["sid"]))
        user = db.get(User, int(payload["sub"]))
        if not sess or sess.revoked_at or not user or not user.is_active or user.must_change_password:
            return None
        return user.id


@router.websocket("/ws")
async def ws_endpoint(ws: WebSocket):
    await ws.accept()
    try:
        # o token vai na primeira mensagem (e não na URL, para não aparecer em logs)
        first = await asyncio.wait_for(ws.receive_text(), timeout=10)
        token = json.loads(first).get("token", "")
        user_id = await asyncio.to_thread(_auth_ws, token)
        if user_id is None:
            await ws.send_text(json.dumps({"type": "error", "message": "não autenticado"}))
            await ws.close(code=4401)
            return
        hub.clients[ws] = user_id
        await ws.send_text(json.dumps({"type": "hello", "last_id": hub.last_id, "server_time": now_utc().isoformat()}))
        while True:
            msg = await ws.receive_text()  # ping do cliente mantém a conexão viva atrás de proxies
            if msg == "ping":
                await ws.send_text('{"type":"pong"}')
    except (WebSocketDisconnect, asyncio.TimeoutError, json.JSONDecodeError):
        pass
    finally:
        hub.clients.pop(ws, None)
