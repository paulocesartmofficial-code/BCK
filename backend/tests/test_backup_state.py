"""Backup interrompido por reinício nunca fica 'em andamento' nem conta como válido."""
from datetime import timedelta

from app.backup_service import mark_interrupted
from app.core import now_utc
from app.db import SessionLocal
from app.models import BackupRecord


def test_stale_running_backup_marked_interrupted(kiko):
    with SessionLocal() as db:
        old = BackupRecord(kind="manual", status="running", started_at=now_utc() - timedelta(hours=1))
        fresh = BackupRecord(kind="manual", status="running", started_at=now_utc())
        db.add_all([old, fresh])
        db.commit()
        old_id, fresh_id = old.id, fresh.id
    assert mark_interrupted() >= 1
    with SessionLocal() as db:
        assert db.get(BackupRecord, old_id).status == "interrupted"
        assert db.get(BackupRecord, old_id).verified is False
        assert db.get(BackupRecord, fresh_id).status == "running"  # ainda pode estar rodando de verdade
        db.get(BackupRecord, fresh_id).status = "failed"
        db.commit()
    items = kiko.get("/api/backups").json()["items"]
    assert any(i["id"] == old_id and i["status"] == "interrupted" for i in items)
