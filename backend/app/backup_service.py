"""Serviço de backup (container bck-backup).

Cada backup:
 1. pg_dump (formato custom) do PostgreSQL + tar dos documentos/anexos;
 2. TESTE DE RESTAURAÇÃO: restaura o dump num banco temporário e confere a contagem de linhas
    das tabelas principais — backup que não restaura é marcado como FALHA;
 3. empacota com manifesto (contagens + SHA-256) e criptografa com `age` (chave pública);
 4. envia cópia ao armazenamento externo (rclone), se configurado;
 5. aplica a retenção: 7 diários, 4 semanais, 6 mensais (+ 10 manuais, 5 pré-atualização).

Uso manual:  python -m app.backup_service once manual|pre_update
"""
import hashlib
import json
import logging
import os
import shutil
import signal
import subprocess
import sys
import tarfile
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

from sqlalchemy import select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert

from .config import get_settings
from .core import emit, now_utc
from .db import SessionLocal
from .models import BackupRecord, BackupRequest, Heartbeat

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s backup: %(message)s")
log = logging.getLogger("bck.backup")

BACKUP_DIR = Path(os.environ.get("BCK_BACKUP_DIR", "/backups"))
RETENTION = {"daily": 7, "weekly": 4, "monthly": 6, "manual": 10, "pre_update": 5}
REMOTE_MAX_AGE = {"daily": "8d", "weekly": "35d", "monthly": "190d", "manual": "60d", "pre_update": "60d"}
CHECK_TABLES = ["users", "clients", "contracts", "installments", "payments", "payment_allocations", "legacy_records", "audit_log", "documents"]
_stop = False


def _pg_env() -> tuple[dict, str]:
    """Converte DATABASE_URL em variáveis PG* (senha nunca aparece na linha de comando)."""
    u = urlparse(get_settings().database_url.replace("+psycopg", ""))
    env = dict(os.environ)
    env.update(PGHOST=u.hostname or "localhost", PGPORT=str(u.port or 5432), PGUSER=u.username or "", PGPASSWORD=u.password or "")
    return env, (u.path or "/").lstrip("/")


def _run(cmd: list[str], env=None, timeout=3600) -> subprocess.CompletedProcess:
    res = subprocess.run(cmd, env=env, capture_output=True, timeout=timeout)
    if res.returncode != 0:
        raise RuntimeError(f"{cmd[0]} falhou: {res.stderr.decode('utf-8', 'replace')[-800:]}")
    return res


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def table_counts(dbname: str | None = None) -> dict[str, int]:
    env, default_db = _pg_env()
    out = {}
    for t in CHECK_TABLES:
        res = _run(["psql", "-At", "-d", dbname or default_db, "-c", f"SELECT count(*) FROM {t}"], env=env, timeout=300)
        out[t] = int(res.stdout.decode().strip() or 0)
    return out


def verify_restore(dump: Path, expected: dict[str, int]) -> str:
    env, dbname = _pg_env()
    check_db = f"{dbname}_restore_check"
    _run(["dropdb", "--if-exists", check_db], env=env)
    _run(["createdb", check_db], env=env)
    try:
        _run(["pg_restore", "--no-owner", "--no-privileges", "--exit-on-error", "-d", check_db, str(dump)], env=env)
        got = table_counts(check_db)
    finally:
        subprocess.run(["dropdb", "--if-exists", check_db], env=env, capture_output=True)
    diffs = {t: (expected[t], got.get(t)) for t in expected if expected[t] != got.get(t)}
    if diffs:
        raise RuntimeError(f"restauração de teste divergiu: {diffs}")
    return "Restauração de teste OK: " + ", ".join(f"{t}={n}" for t, n in got.items())


def apply_retention(kind: str) -> None:
    folder = BACKUP_DIR / kind
    files = sorted(folder.glob("bck-*"), key=lambda p: p.stat().st_mtime, reverse=True)
    for old in files[RETENTION.get(kind, 7):]:
        old.unlink(missing_ok=True)
        Path(str(old) + ".sha256").unlink(missing_ok=True)
    s = get_settings()
    if s.backup_rclone_remote:
        subprocess.run(["rclone", "delete", f"{s.backup_rclone_remote}/{kind}", "--min-age", REMOTE_MAX_AGE.get(kind, "60d")], capture_output=True, timeout=600)


def run_backup(kind: str) -> int:
    s = get_settings()
    with SessionLocal() as db:
        rec = BackupRecord(kind=kind, status="running")
        db.add(rec)
        db.commit()
        rec_id = rec.id
    stamp = datetime.now(s.tz).strftime("%Y%m%d-%H%M%S")
    work = BACKUP_DIR / "tmp" / stamp
    work.mkdir(parents=True, exist_ok=True)
    try:
        env, dbname = _pg_env()
        counts = table_counts()
        dump = work / "database.dump"
        _run(["pg_dump", "-Fc", "--no-owner", "-d", dbname, "-f", str(dump)], env=env)
        details = verify_restore(dump, counts)
        files_tar = work / "files.tar.gz"
        data_dir = Path(s.data_dir)
        with tarfile.open(files_tar, "w:gz") as tar:
            for sub in ("documents", "imports"):
                if (data_dir / sub).exists():
                    tar.add(data_dir / sub, arcname=sub)
        with tarfile.open(files_tar, "r:gz") as tar:  # confere integridade do pacote de arquivos
            n_files = sum(1 for m in tar.getmembers() if m.isfile())
        manifest = {
            "created_at": now_utc().isoformat(),
            "kind": kind,
            "database": dbname,
            "table_counts": counts,
            "files_in_archive": n_files,
            "database_dump_sha256": sha256_file(dump),
            "files_tar_sha256": sha256_file(files_tar),
            "format": "bck-backup-v1",
        }
        (work / "manifest.json").write_text(json.dumps(manifest, indent=2))
        bundle = work / f"bck-{kind}-{stamp}.tar"
        with tarfile.open(bundle, "w") as tar:
            for f in ("manifest.json", "database.dump", "files.tar.gz"):
                tar.add(work / f, arcname=f)
        if s.backup_age_recipient:
            final_tmp = work / (bundle.name + ".age")
            _run(["age", "-r", s.backup_age_recipient, "-o", str(final_tmp), str(bundle)])
        elif s.is_production:
            raise RuntimeError("BACKUP_AGE_RECIPIENT não configurado: em produção o backup precisa ser criptografado")
        else:
            final_tmp = bundle
        dest_dir = BACKUP_DIR / kind
        dest_dir.mkdir(parents=True, exist_ok=True)
        final = dest_dir / final_tmp.name
        shutil.move(str(final_tmp), final)
        digest = sha256_file(final)
        Path(str(final) + ".sha256").write_text(f"{digest}  {final.name}\n")
        offsite = "não configurado (backup só nesta VPS — configure BACKUP_RCLONE_REMOTE)"
        if s.backup_rclone_remote:
            try:
                _run(["rclone", "copy", str(final), f"{s.backup_rclone_remote}/{kind}/"], timeout=3600)
                _run(["rclone", "copy", str(final) + ".sha256", f"{s.backup_rclone_remote}/{kind}/"], timeout=600)
                offsite = f"enviado para {s.backup_rclone_remote}/{kind}/"
            except Exception as e:
                offsite = f"FALHA no envio externo: {e}"[:200]
        apply_retention(kind)
        with SessionLocal() as db:
            rec = db.get(BackupRecord, rec_id)
            rec.status = "ok"
            rec.file_name = f"{kind}/{final.name}"
            rec.size = final.stat().st_size
            rec.sha256 = digest
            rec.verified = True
            rec.verify_details = details + f"; arquivos no pacote={n_files}"
            rec.offsite_status = offsite
            rec.finished_at = now_utc()
            emit(db, "backup", rec_id, "ok", None)
            db.commit()
        log.info("backup %s concluído: %s (%s)", kind, final.name, offsite)
    except Exception as e:
        log.exception("backup %s falhou", kind)
        with SessionLocal() as db:
            rec = db.get(BackupRecord, rec_id)
            rec.status, rec.error, rec.finished_at = "failed", str(e)[:2000], now_utc()
            emit(db, "backup", rec_id, "failed", None)
            db.commit()
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return rec_id


def scheduled_kind(now_local: datetime) -> str:
    if now_local.day == 1:
        return "monthly"
    if now_local.weekday() == 6:
        return "weekly"
    return "daily"


def _beat(info: dict) -> None:
    with SessionLocal() as db:
        stmt = pg_insert(Heartbeat).values(service="backup", beat_at=now_utc(), info=info)
        db.execute(stmt.on_conflict_do_update(index_elements=["service"], set_={"beat_at": now_utc(), "info": info}))
        db.commit()


def mark_interrupted(older_than_minutes: int = 10) -> int:
    """Backups que ficaram "em andamento" porque o serviço parou no meio (queda, reinício) viram
    "interrompido" — nunca contam como válidos."""
    from datetime import timedelta

    with SessionLocal() as db:
        rows = db.scalars(select(BackupRecord).where(BackupRecord.status == "running", BackupRecord.started_at < now_utc() - timedelta(minutes=older_than_minutes))).all()
        for r in rows:
            r.status, r.finished_at = "interrupted", now_utc()
            r.error = "Serviço de backup reiniciado durante a execução; arquivo descartado."
        db.commit()
        if rows:
            log.warning("%d backup(s) interrompido(s) marcados", len(rows))
        return len(rows)


def loop() -> None:
    def stop(*_):
        global _stop
        _stop = True

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    mark_interrupted()
    s = get_settings()
    delay = 10
    log.info("serviço de backup iniciado (diário às %02dh, %s)", s.backup_hour, s.timezone)
    while not _stop:
        try:
            now_local = datetime.now(s.tz)
            with SessionLocal() as db:
                req = db.scalar(select(BackupRequest).where(BackupRequest.picked_at.is_(None)).order_by(BackupRequest.id).limit(1))
                if req:
                    req.picked_at = now_utc()
                    db.commit()
                    req_id = req.id
                else:
                    req_id = None
                start_of_day = now_local.replace(hour=0, minute=0, second=0, microsecond=0)
                done_today = db.scalar(
                    select(BackupRecord.id).where(BackupRecord.kind.in_(["daily", "weekly", "monthly"]), BackupRecord.status == "ok", BackupRecord.started_at >= start_of_day).limit(1)
                )
            if req_id:
                bid = run_backup("manual")
                with SessionLocal() as db:
                    db.get(BackupRequest, req_id).backup_id = bid
                    db.commit()
            elif now_local.hour >= s.backup_hour and not done_today:
                # tenta no máximo uma vez por hora se falhar (sem loop de reexecução)
                with SessionLocal() as db:
                    recent_fail = db.scalar(select(BackupRecord.id).where(BackupRecord.status == "failed", BackupRecord.started_at >= now_utc().replace(minute=0, second=0)).limit(1))
                if not recent_fail:
                    run_backup(scheduled_kind(now_local))
            _beat({"backup_hour": s.backup_hour, "offsite": bool(s.backup_rclone_remote), "encrypted": bool(s.backup_age_recipient)})
            delay = 10
            for _ in range(30):
                if _stop:
                    break
                time.sleep(1)
        except Exception as e:
            log.warning("ciclo do backup falhou (%s); nova tentativa em %ss", e, delay)
            time.sleep(delay)
            delay = min(delay * 2, 300)


def main() -> None:
    os.umask(0o077)  # backups legíveis só pelo usuário do serviço
    if len(sys.argv) >= 2 and sys.argv[1] == "once":
        kind = sys.argv[2] if len(sys.argv) > 2 else "manual"
        rec_id = run_backup(kind)
        with SessionLocal() as db:
            rec = db.get(BackupRecord, rec_id)
            print(json.dumps({"status": rec.status, "file": rec.file_name, "verified": rec.verified, "details": rec.verify_details, "offsite": rec.offsite_status, "error": rec.error}, ensure_ascii=False, indent=2))
            sys.exit(0 if rec.status == "ok" else 1)
    loop()


if __name__ == "__main__":
    main()
