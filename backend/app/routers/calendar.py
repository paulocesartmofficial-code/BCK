import uuid
from datetime import date, datetime, time, timedelta

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..core import AuthContext, audit, check_version, get_admin, get_one, now_utc, snapshot, users_by_id
from ..db import get_db
from ..models import CalendarEvent, Client, Contract, Installment, LegacyRecord, Notification, NotificationRead

router = APIRouter(prefix="/api", tags=["agenda e notificações"])


class EventIn(BaseModel):
    title: str = Field(min_length=2, max_length=160)
    kind: str = "compromisso"
    starts_at: datetime
    ends_at: datetime | None = None
    notes: str | None = Field(None, max_length=4000)
    remind_minutes_before: int | None = Field(None, ge=0, le=60 * 24 * 14)
    client_id: uuid.UUID | None = None
    contract_id: uuid.UUID | None = None
    version: int | None = None

    @field_validator("kind")
    @classmethod
    def _kind(cls, v):
        if v not in {"compromisso", "conferencia", "lembrete"}:
            raise ValueError("tipo inválido")
        return v

    @field_validator("starts_at", "ends_at")
    @classmethod
    def _tz(cls, v):
        if v is not None and v.tzinfo is None:  # sem fuso = horário de Brasília
            v = v.replace(tzinfo=get_settings().tz)
        return v


def event_out(e: CalendarEvent, names: dict[int, str]) -> dict:
    return {
        "id": str(e.id),
        "type": "event",
        "title": e.title,
        "kind": e.kind,
        "starts_at": e.starts_at,
        "ends_at": e.ends_at,
        "notes": e.notes,
        "remind_minutes_before": e.remind_minutes_before,
        "client_id": str(e.client_id) if e.client_id else None,
        "contract_id": str(e.contract_id) if e.contract_id else None,
        "done_at": e.done_at,
        "created_by": names.get(e.created_by),
        "version": e.version,
    }


@router.get("/calendar")
def calendar_view(date_from: date, date_to: date, ctx: AuthContext = Depends(get_admin), db: Session = Depends(get_db)):
    if (date_to - date_from).days > 62:
        raise HTTPException(400, "Período máximo de 62 dias")
    tz = get_settings().tz
    start = datetime.combine(date_from, time.min, tz)
    end = datetime.combine(date_to, time.max, tz)
    names = users_by_id(db)
    events = db.scalars(
        select(CalendarEvent)
        .where(CalendarEvent.archived_at.is_(None), CalendarEvent.starts_at >= start, CalendarEvent.starts_at <= end)
        .order_by(CalendarEvent.starts_at)
    )
    # vencimentos: somente contratos ATIVOS (contestados/em conferência não aparecem como vencimento)
    dues = db.execute(
        select(Installment, Contract, Client)
        .join(Contract, Installment.contract_id == Contract.id)
        .join(Client, Contract.client_id == Client.id)
        .where(Contract.status == "active", Installment.due_date >= date_from, Installment.due_date <= date_to)
        .order_by(Installment.due_date)
    ).all()
    return {
        "events": [event_out(e, names) for e in events],
        "dues": [
            {
                "type": "due",
                "installment_id": str(i.id),
                "contract_id": str(k.id),
                "contract_number": k.number,
                "client_id": str(c.id),
                "client_name": c.full_name,
                "number": i.number,
                "due_date": i.due_date,
                "amount": str(i.amount),
                "open_amount": str(i.amount - i.paid_amount),
                "paid": i.paid_amount >= i.amount,
            }
            for i, k, c in dues
        ],
    }


@router.post("/events", status_code=201)
def create_event(body: EventIn, request: Request, ctx: AuthContext = Depends(get_admin), db: Session = Depends(get_db)):
    e = CalendarEvent(**body.model_dump(exclude={"version"}), created_by=ctx.user.id)
    db.add(e)
    db.flush()
    audit(db, ctx.user, "create", "event", e.id, after=snapshot(e), request=request)
    db.commit()
    return event_out(e, users_by_id(db))


@router.put("/events/{event_id}")
def update_event(event_id: uuid.UUID, body: EventIn, request: Request, ctx: AuthContext = Depends(get_admin), db: Session = Depends(get_db)):
    e = get_one(db, CalendarEvent, event_id, "Compromisso")
    before = snapshot(e)
    check_version(e, body.version)
    for k, v in body.model_dump(exclude={"version"}).items():
        setattr(e, k, v)
    e.reminded_at = None
    db.flush()
    audit(db, ctx.user, "update", "event", e.id, before=before, after=snapshot(e), request=request)
    db.commit()
    return event_out(e, users_by_id(db))


@router.post("/events/{event_id}/done")
def done_event(event_id: uuid.UUID, request: Request, ctx: AuthContext = Depends(get_admin), db: Session = Depends(get_db)):
    e = get_one(db, CalendarEvent, event_id, "Compromisso")
    e.done_at = None if e.done_at else now_utc()
    e.version += 1
    audit(db, ctx.user, "update", "event", e.id, after=snapshot(e), request=request)
    db.commit()
    return event_out(e, users_by_id(db))


@router.delete("/events/{event_id}")
def archive_event(event_id: uuid.UUID, request: Request, ctx: AuthContext = Depends(get_admin), db: Session = Depends(get_db)):
    e = get_one(db, CalendarEvent, event_id, "Compromisso")
    e.archived_at = now_utc()
    audit(db, ctx.user, "archive", "event", e.id, request=request)
    db.commit()
    return {"ok": True}


# ---------------------------------------------------------------- notificações (lidas pelo app Android via WorkManager)
def notification_out(n: Notification, r: NotificationRead | None) -> dict:
    return {
        "id": n.id,
        "kind": n.kind,
        "title": n.title,
        "body": n.body,
        "ref_type": n.ref_type,
        "ref_id": n.ref_id,
        "created_at": n.created_at,
        "delivered_at": r.delivered_at if r else None,
        "read_at": r.read_at if r else None,
    }


@router.get("/notifications")
def list_notifications(limit: int = 50, ctx: AuthContext = Depends(get_admin), db: Session = Depends(get_db)):
    rows = db.execute(
        select(Notification, NotificationRead)
        .outerjoin(NotificationRead, and_(NotificationRead.notification_id == Notification.id, NotificationRead.user_id == ctx.user.id))
        .order_by(Notification.id.desc())
        .limit(min(limit, 200))
    ).all()
    unread = db.scalar(
        select(func.count())
        .select_from(Notification)
        .outerjoin(NotificationRead, and_(NotificationRead.notification_id == Notification.id, NotificationRead.user_id == ctx.user.id))
        .where(or_(NotificationRead.read_at.is_(None), NotificationRead.notification_id.is_(None)))
    )
    return {"items": [notification_out(n, r) for n, r in rows], "unread": unread}


@router.post("/notifications/pull")
def pull_notifications(ctx: AuthContext = Depends(get_admin), db: Session = Depends(get_db)):
    """Entrega notificações ainda não entregues a ESTE administrador e marca como entregues.
    Usado pelo agendador do Android (funciona com o app fechado)."""
    rows = db.scalars(
        select(Notification)
        .outerjoin(NotificationRead, and_(NotificationRead.notification_id == Notification.id, NotificationRead.user_id == ctx.user.id))
        .where(NotificationRead.notification_id.is_(None), Notification.created_at > now_utc() - timedelta(days=3))
        .order_by(Notification.id)
        .limit(20)
    ).all()
    for n in rows:
        db.add(NotificationRead(notification_id=n.id, user_id=ctx.user.id, delivered_at=now_utc()))
    db.commit()
    return [notification_out(n, None) for n in rows]


@router.post("/notifications/read-all")
def read_all(ctx: AuthContext = Depends(get_admin), db: Session = Depends(get_db)):
    ids = db.scalars(select(Notification.id)).all()
    existing = {r.notification_id: r for r in db.scalars(select(NotificationRead).where(NotificationRead.user_id == ctx.user.id))}
    for nid in ids:
        r = existing.get(nid)
        if r is None:
            db.add(NotificationRead(notification_id=nid, user_id=ctx.user.id, delivered_at=now_utc(), read_at=now_utc()))
        elif r.read_at is None:
            r.read_at = now_utc()
    db.commit()
    return {"ok": True}
