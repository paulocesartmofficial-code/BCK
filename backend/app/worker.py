"""Processo de fundo (container bck-worker): importações, lembretes, avisos de vencimento e monitoramento.

Roda independente dos celulares/navegadores. Encerra de forma graciosa ao receber SIGTERM
(docker stop) e, se o banco cair, tenta de novo com espera progressiva (sem loop agressivo).
"""
import logging
import signal
import time
from datetime import datetime, timedelta

import httpx
from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert

from .config import get_settings
from .core import emit, now_utc
from .db import SessionLocal
from .models import BackupRecord, CalendarEvent, ChangeEvent, Contract, Heartbeat, ImportBatch, Installment, Notification, PushSubscription
from .routers.system import disk_usage
from .services import webpush
from .services.importer import process_batch

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s worker: %(message)s")
log = logging.getLogger("bck.worker")
_stop = False


def _handle_stop(*_):
    global _stop
    _stop = True
    log.info("sinal de parada recebido; finalizando após a tarefa atual")


def notify(db, kind: str, title: str, body: str, dedupe: str, ref_type=None, ref_id=None) -> None:
    stmt = pg_insert(Notification).values(kind=kind, title=title, body=body, dedupe_key=dedupe, ref_type=ref_type, ref_id=ref_id).on_conflict_do_nothing(index_elements=["dedupe_key"])
    if db.execute(stmt).rowcount:
        emit(db, "notification", None, "create", None)


def heartbeat(db, info: dict) -> None:
    stmt = pg_insert(Heartbeat).values(service="worker", beat_at=now_utc(), info=info)
    db.execute(stmt.on_conflict_do_update(index_elements=["service"], set_={"beat_at": now_utc(), "info": info}))


def process_imports(db) -> int:
    batch = db.scalar(select(ImportBatch).where(ImportBatch.status == "uploaded").order_by(ImportBatch.created_at).with_for_update(skip_locked=True).limit(1))
    if not batch:
        return 0
    log.info("processando importação %s", batch.id)
    try:
        process_batch(db, batch)
        s = batch.summary or {}
        notify(db, "importacao", "Importação pronta para revisão", f"{batch.label}: {s.get('rows', 0)} registros lidos, {s.get('incomplete', 0)} incompletos, {s.get('duplicate', 0)} possíveis duplicados.", f"import:{batch.id}:{batch.status}", "import", str(batch.id))
        emit(db, "import", batch.id, "processed", None)
        db.commit()
    except Exception as e:
        db.rollback()
        log.exception("falha na importação %s", batch.id)
        batch = db.get(ImportBatch, batch.id)
        batch.status, batch.error = "failed", f"{type(e).__name__}: {e}"[:1000]
        emit(db, "import", batch.id, "failed", None)
        db.commit()
    return 1


def event_reminders(db) -> None:
    now = now_utc()
    rows = db.scalars(
        select(CalendarEvent).where(
            CalendarEvent.archived_at.is_(None), CalendarEvent.done_at.is_(None), CalendarEvent.reminded_at.is_(None),
            CalendarEvent.remind_minutes_before.is_not(None), CalendarEvent.starts_at > now - timedelta(hours=12),
        )
    ).all()
    tz = get_settings().tz
    for e in rows:
        if e.starts_at - timedelta(minutes=e.remind_minutes_before) <= now:
            notify(db, "lembrete", f"Lembrete: {e.title}", f"{e.starts_at.astimezone(tz):%d/%m às %H:%M}" + (f" — {e.notes[:120]}" if e.notes else ""), f"event:{e.id}:{e.starts_at.isoformat()}", "event", str(e.id))
            e.reminded_at = now


def due_summaries(db, local_now: datetime) -> None:
    """Resumo diário (08h) de vencimentos — só de contratos ATIVOS. Contestados/em conferência nunca entram."""
    if local_now.hour < 8:
        return
    today = local_now.date()
    for label, day in (("hoje", today), ("amanhã", today + timedelta(days=1))):
        n, total = db.execute(
            select(func.count(), func.coalesce(func.sum(Installment.amount - Installment.paid_amount), 0))
            .join(Contract)
            .where(Contract.status == "active", Installment.paid_amount < Installment.amount, Installment.due_date == day)
        ).one()
        if n:
            from .finance import brl

            notify(db, "vencimento", f"{n} vencimento(s) {label}", f"Total previsto: {brl(total)}. Veja a agenda para detalhes.", f"due:{day.isoformat()}:{label}", "calendar", day.isoformat())


def health_checks(db, local_now: datetime) -> None:
    du = disk_usage()
    if du["percent_used"] >= 85:
        notify(db, "sistema", "Pouco espaço em disco no servidor", f"Uso de {du['percent_used']}%. Libere espaço ou amplie o disco.", f"disk:{local_now.date()}")
    last_ok = db.scalar(select(BackupRecord.finished_at).where(BackupRecord.status == "ok").order_by(BackupRecord.id.desc()).limit(1))
    if local_now.hour >= 9 and (last_ok is None or now_utc() - last_ok > timedelta(hours=26)):
        notify(db, "backup", "Backup atrasado", "Nenhum backup concluído nas últimas 26 horas. Verifique o serviço de backup.", f"backup-overdue:{local_now.date()}")
    last_failed = db.scalar(select(BackupRecord).where(BackupRecord.status == "failed").order_by(BackupRecord.id.desc()).limit(1))
    if last_failed and last_failed.finished_at and now_utc() - last_failed.finished_at < timedelta(hours=24):
        notify(db, "backup", "Falha no backup", (last_failed.error or "erro desconhecido")[:300], f"backup-failed:{last_failed.id}")


PUSH_URLS = {"contract": "/#/contratos/{id}", "import": "/#/importacoes/{id}", "event": "/#/agenda", "backup": "/#/configuracoes"}


def push_notifications(db) -> int:
    """Envia por Web Push as notificações novas para os aparelhos inscritos (funciona com o app fechado)."""
    pending = db.scalars(
        select(Notification).where(Notification.pushed_at.is_(None), Notification.created_at > now_utc() - timedelta(hours=12)).order_by(Notification.id).limit(20)
    ).all()
    if not pending:
        return 0
    subs = db.scalars(select(PushSubscription)).all()
    if not subs:
        for n in pending:
            n.pushed_at = now_utc()
        return 0
    v = webpush.get_vapid(db)
    sent = 0
    with httpx.Client(timeout=15) as client:
        for n in pending:
            url = PUSH_URLS.get(n.ref_type or n.kind, "/#/").format(id=n.ref_id or "")
            msg = {"title": n.title, "body": n.body[:240], "url": url, "tag": f"bck-{n.id}"}
            for s in subs:
                if s.failures >= 20:  # aparelho com falha persistente: para de tentar até ser reinscrito
                    continue
                r = webpush.send(v, s.endpoint, s.p256dh, s.auth, msg, client=client)
                if r.ok:
                    s.last_success_at, s.failures = now_utc(), 0
                    sent += 1
                elif r.gone:
                    db.delete(s)
                else:
                    s.failures += 1
                    log.warning("push falhou (%s): %s", r.status, r.error)
            n.pushed_at = now_utc()
    return sent


def housekeeping(db) -> None:
    db.execute(delete(ChangeEvent).where(ChangeEvent.created_at < now_utc() - timedelta(days=30)))


def tick(state: dict) -> None:
    s = get_settings()
    local_now = datetime.now(s.tz)
    with SessionLocal() as db:
        while not _stop and process_imports(db):
            pass
        event_reminders(db)
        db.flush()
        try:
            push_notifications(db)
        except Exception as e:  # push nunca derruba o ciclo do worker
            log.warning("envio de push falhou: %s", e)
        if state.get("last_minute_check") != local_now.strftime("%Y%m%d%H%M")[:-1]:  # a cada ~10 min
            due_summaries(db, local_now)
            health_checks(db, local_now)
            state["last_minute_check"] = local_now.strftime("%Y%m%d%H%M")[:-1]
        if state.get("housekeeping") != local_now.date():
            housekeeping(db)
            state["housekeeping"] = local_now.date()
        heartbeat(db, {"pid_started": state["started"]})
        db.commit()


def main() -> None:
    signal.signal(signal.SIGTERM, _handle_stop)
    signal.signal(signal.SIGINT, _handle_stop)
    state = {"started": now_utc().isoformat()}
    delay = 5
    log.info("worker iniciado")
    while not _stop:
        try:
            tick(state)
            delay = 5
            for _ in range(15):  # ~15 s entre ciclos, verificando o sinal de parada a cada segundo
                if _stop:
                    break
                time.sleep(1)
        except Exception as e:
            log.warning("ciclo falhou (%s); nova tentativa em %ss", e, delay)
            time.sleep(delay)
            delay = min(delay * 2, 120)
    log.info("worker finalizado")


if __name__ == "__main__":
    main()
