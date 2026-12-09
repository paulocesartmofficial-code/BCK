"""Inscrição de aparelhos para notificações Web Push (lembretes com o app fechado)."""

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core import AuthContext, audit, get_admin, now_utc
from ..db import get_db
from ..models import PushSubscription
from ..services import webpush

router = APIRouter(prefix="/api/push", tags=["notificações push"])


class Keys(BaseModel):
    p256dh: str = Field(min_length=80, max_length=200)
    auth: str = Field(min_length=16, max_length=100)


class SubscriptionIn(BaseModel):
    endpoint: str = Field(min_length=20, max_length=2000)
    keys: Keys
    device_name: str | None = Field(None, max_length=120)


class EndpointIn(BaseModel):
    endpoint: str = Field(min_length=20, max_length=2000)


@router.get("/config")
def config(ctx: AuthContext = Depends(get_admin), db: Session = Depends(get_db)):
    key = webpush.public_key(db)
    db.commit()
    mine = db.scalars(select(PushSubscription).where(PushSubscription.user_id == ctx.user.id)).all()
    return {
        "enabled": True,
        "public_key": key,
        "devices": [{"id": s.id, "device_name": s.device_name, "created_at": s.created_at, "last_success_at": s.last_success_at, "endpoint_host": s.endpoint.split("/")[2]} for s in mine],
    }


@router.post("/subscribe", status_code=201)
def subscribe(body: SubscriptionIn, request: Request, ctx: AuthContext = Depends(get_admin), db: Session = Depends(get_db)):
    if not webpush.endpoint_allowed(body.endpoint):
        raise HTTPException(400, "Serviço de notificação não reconhecido")
    try:
        webpush.encrypt(b"teste", body.keys.p256dh, body.keys.auth)  # valida as chaves do aparelho
    except Exception as e:
        raise HTTPException(400, "Chaves de inscrição inválidas") from e
    sub = db.scalar(select(PushSubscription).where(PushSubscription.endpoint == body.endpoint))
    if sub is None:
        sub = PushSubscription(endpoint=body.endpoint, user_id=ctx.user.id, p256dh=body.keys.p256dh, auth=body.keys.auth)
        db.add(sub)
    sub.user_id, sub.p256dh, sub.auth, sub.failures = ctx.user.id, body.keys.p256dh, body.keys.auth, 0
    sub.device_name = (body.device_name or request.headers.get("user-agent", ""))[:120]
    db.flush()
    audit(db, ctx.user, "push_subscribe", "user", ctx.user.id, after={"device": sub.device_name}, request=request, sync=False)
    db.commit()
    return {"ok": True, "id": sub.id}


@router.post("/unsubscribe")
def unsubscribe(body: EndpointIn, ctx: AuthContext = Depends(get_admin), db: Session = Depends(get_db)):
    sub = db.scalar(select(PushSubscription).where(PushSubscription.endpoint == body.endpoint, PushSubscription.user_id == ctx.user.id))
    if sub:
        db.delete(sub)
        db.commit()
    return {"ok": True}


@router.delete("/devices/{sub_id}")
def remove_device(sub_id: int, ctx: AuthContext = Depends(get_admin), db: Session = Depends(get_db)):
    sub = db.get(PushSubscription, sub_id)
    if sub is None or sub.user_id != ctx.user.id:
        raise HTTPException(404, "Aparelho não encontrado")
    db.delete(sub)
    db.commit()
    return {"ok": True}


@router.post("/test")
def test(ctx: AuthContext = Depends(get_admin), db: Session = Depends(get_db)):
    subs = db.scalars(select(PushSubscription).where(PushSubscription.user_id == ctx.user.id)).all()
    if not subs:
        raise HTTPException(400, "Nenhum aparelho inscrito. Ative as notificações primeiro.")
    v = webpush.get_vapid(db)
    sent = 0
    errors = []
    for s in subs:
        r = webpush.send(v, s.endpoint, s.p256dh, s.auth, {"title": "BCK Finance", "body": "Teste de notificação: este aparelho vai receber os lembretes.", "url": "/#/agenda", "tag": "bck-test"}, ttl=600)
        if r.ok:
            sent += 1
            s.last_success_at, s.failures = now_utc(), 0
        elif r.gone:
            db.delete(s)
        else:
            errors.append(f"{s.device_name or 'aparelho'}: {r.status} {r.error or ''}".strip())
    db.commit()
    return {"sent": sent, "errors": errors}
