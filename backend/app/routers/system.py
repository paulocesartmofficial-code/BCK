import os
import shutil
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from .. import __version__
from ..config import get_settings
from ..core import AuthContext, audit, get_admin, now_utc, users_by_id
from ..db import SessionLocal, get_db
from ..models import AppSetting, AuditLog, BackupRecord, BackupRequest, ExportLog, Heartbeat

router = APIRouter(tags=["sistema"])


@router.get("/health")
def health():
    """Vivo: o processo responde (não consulta o banco, para o Docker não reiniciar a API por queda do banco)."""
    return {"status": "ok", "version": __version__}


@router.get("/ready")
def ready():
    """Pronto: consegue falar com o banco e o esquema está migrado."""
    try:
        with SessionLocal() as db:
            db.execute(text("SELECT 1"))
            rev = db.execute(text("SELECT version_num FROM alembic_version")).scalar()
        return {"status": "ready", "db": "ok", "migration": rev}
    except Exception as e:
        return JSONResponse(status_code=503, content={"status": "not_ready", "error": type(e).__name__})


def disk_usage() -> dict:
    s = get_settings()
    path = s.data_dir if os.path.exists(s.data_dir) else "/"
    du = shutil.disk_usage(path)
    return {"total": du.total, "used": du.used, "free": du.free, "percent_used": round(du.used * 100 / du.total, 1)}


@router.get("/api/system/status")
def system_status(ctx: AuthContext = Depends(get_admin), db: Session = Depends(get_db)):
    now = now_utc()
    beats = {h.service: h for h in db.scalars(select(Heartbeat))}

    def beat(name: str, max_age_s: int):
        h = beats.get(name)
        if not h:
            return {"status": "desconhecido", "last": None}
        ok = (now - h.beat_at).total_seconds() <= max_age_s
        return {"status": "ok" if ok else "atrasado", "last": h.beat_at, "info": h.info}

    last_ok = db.scalar(select(BackupRecord).where(BackupRecord.status == "ok").order_by(BackupRecord.id.desc()).limit(1))
    last_any = db.scalar(select(BackupRecord).order_by(BackupRecord.id.desc()).limit(1))
    s = get_settings()
    db_size = db.execute(text("SELECT pg_database_size(current_database())")).scalar()
    from .sync import hub

    return {
        "version": __version__,
        "environment": s.environment,
        "server_time": now,
        "timezone": s.timezone,
        "database": {"status": "ok", "size_bytes": db_size},
        "worker": beat("worker", 180),
        "backup_service": beat("backup", 600),
        "disk": disk_usage(),
        "sync_clients": len(hub.clients),
        "last_backup_ok": last_ok.finished_at if last_ok else None,
        "last_backup_status": last_any.status if last_any else None,
        "backup_overdue": (last_ok is None) or (now - last_ok.finished_at > timedelta(hours=26)),
        "offsite_configured": bool(s.backup_rclone_remote),
        "encryption_configured": bool(s.backup_age_recipient),
        "legal_max_monthly_rate": str(s.legal_max_monthly_rate),
    }


# ---------------------------------------------------------------- configurações gerais
DEFAULT_SETTINGS = {
    "company": {"name": "BCK Finance", "document": "", "phone": "", "receipt_footer": "Documento emitido pelo sistema BCK Finance."},
}


class SettingIn(BaseModel):
    value: dict


@router.get("/api/settings")
def get_app_settings(ctx: AuthContext = Depends(get_admin), db: Session = Depends(get_db)):
    out = {k: dict(v) for k, v in DEFAULT_SETTINGS.items()}
    for s in db.scalars(select(AppSetting).where(AppSetting.key.in_(list(DEFAULT_SETTINGS)))):  # chaves internas (ex.: _vapid) nunca saem
        out[s.key] = {**out.get(s.key, {}), **(s.value or {})}
    return out


@router.put("/api/settings/{key}")
def put_app_setting(key: str, body: SettingIn, request: Request, ctx: AuthContext = Depends(get_admin), db: Session = Depends(get_db)):
    if key not in DEFAULT_SETTINGS:
        raise HTTPException(404, "Configuração desconhecida")
    allowed = set(DEFAULT_SETTINGS[key])
    value = {k: str(v)[:300] for k, v in body.value.items() if k in allowed}
    s = db.get(AppSetting, key)
    before = s.value if s else None
    if s is None:
        s = AppSetting(key=key, value=value, updated_by=ctx.user.id)
        db.add(s)
    else:
        s.value = {**(s.value or {}), **value}
        s.updated_by = ctx.user.id
    audit(db, ctx.user, "update", "settings", key, before=before, after=s.value, request=request)
    db.commit()
    return s.value


# ---------------------------------------------------------------- backups
@router.get("/api/backups")
def list_backups(ctx: AuthContext = Depends(get_admin), db: Session = Depends(get_db)):
    rows = db.scalars(select(BackupRecord).order_by(BackupRecord.id.desc()).limit(60))
    pending = db.scalar(select(func.count()).select_from(BackupRequest).where(BackupRequest.picked_at.is_(None)))
    return {
        "pending_requests": pending,
        "items": [
            {
                "id": b.id,
                "kind": b.kind,
                "status": b.status,
                "file_name": b.file_name,
                "size": b.size,
                "sha256": b.sha256,
                "verified": b.verified,
                "verify_details": b.verify_details,
                "offsite_status": b.offsite_status,
                "error": b.error,
                "started_at": b.started_at,
                "finished_at": b.finished_at,
            }
            for b in rows
        ],
    }


@router.post("/api/backups/request", status_code=202)
def request_backup(request: Request, ctx: AuthContext = Depends(get_admin), db: Session = Depends(get_db)):
    if db.scalar(select(func.count()).select_from(BackupRequest).where(BackupRequest.picked_at.is_(None))):
        return {"ok": True, "message": "Já existe um backup manual na fila."}
    db.add(BackupRequest(requested_by=ctx.user.id))
    audit(db, ctx.user, "request", "backup", None, request=request)
    db.commit()
    return {"ok": True, "message": "Backup solicitado. Ele começa em até 1 minuto."}


# ---------------------------------------------------------------- auditoria
@router.get("/api/audit")
def audit_list(
    entity_type: str | None = None,
    entity_id: str | None = None,
    page: int = 1,
    page_size: int = 50,
    ctx: AuthContext = Depends(get_admin),
    db: Session = Depends(get_db),
):
    page_size = max(1, min(page_size, 200))
    stmt = select(AuditLog)
    if entity_type:
        stmt = stmt.where(AuditLog.entity_type == entity_type)
    if entity_id:
        stmt = stmt.where(AuditLog.entity_id == entity_id)
    total = db.scalar(select(func.count()).select_from(stmt.subquery()))
    names = users_by_id(db)
    rows = db.scalars(stmt.order_by(AuditLog.id.desc()).offset((page - 1) * page_size).limit(page_size))
    return {
        "total": total,
        "items": [
            {
                "id": a.id,
                "who": names.get(a.user_id, "Sistema"),
                "action": a.action,
                "entity_type": a.entity_type,
                "entity_id": a.entity_id,
                "reason": a.reason,
                "before": a.before,
                "after": a.after,
                "ip": a.ip,
                "at": a.created_at,
            }
            for a in rows
        ],
    }


@router.get("/api/exports/history")
def export_history(ctx: AuthContext = Depends(get_admin), db: Session = Depends(get_db)):
    names = users_by_id(db)
    rows = db.scalars(select(ExportLog).order_by(ExportLog.id.desc()).limit(100))
    return [{"id": e.id, "who": names.get(e.user_id), "report": e.report, "format": e.fmt, "params": e.params, "at": e.created_at} for e in rows]
