import uuid

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..core import AuthContext, audit, get_admin, get_one, now_utc, snapshot, users_by_id
from ..db import get_db
from ..models import Client, Contract, ImportBatch, ImportFile, ImportRow, LegacyRecord
from ..services import importer
from ..services.storage import KIND_MIME, abs_path, save_upload

router = APIRouter(prefix="/api", tags=["importação"])

IMPORT_TYPES = {"pdf", "png", "jpg", "webp", "doc", "docx", "xls", "xlsx", "xlsm", "csv", "json"}
MAX_FILES = 30


class RowPatch(BaseModel):
    mapped: dict | None = None
    status: str | None = None  # approved | rejected | pending
    link_client_id: uuid.UUID | None = None
    create_new_client: bool = False


class ReasonIn(BaseModel):
    reason: str = Field(min_length=5, max_length=2000)


class ConfirmIn(BaseModel):
    confirm: bool


class LegacyReviewIn(BaseModel):
    review_status: str
    notes: str = Field(min_length=3, max_length=4000)
    client_id: uuid.UUID | None = None


class LegacyConvertIn(BaseModel):
    contract_id: uuid.UUID


def batch_out(b: ImportBatch, names: dict[int, str]) -> dict:
    return {
        "id": str(b.id),
        "label": b.label,
        "status": b.status,
        "summary": b.summary,
        "error": b.error,
        "created_by": names.get(b.created_by),
        "created_at": b.created_at,
        "committed_at": b.committed_at,
        "committed_by": names.get(b.committed_by) if b.committed_by else None,
        "reverted_at": b.reverted_at,
        "revert_reason": b.revert_reason,
        "files": [
            {"id": str(f.id), "name": f.original_name, "kind": f.kind, "size": f.size, "sha256": f.sha256, "status": f.status, "method": f.method, "error": f.error, "text_excerpt": f.text_excerpt}
            for f in b.files
        ],
    }


def row_out(r: ImportRow) -> dict:
    return {
        "id": r.id,
        "source_ref": r.source_ref,
        "raw": {k: v for k, v in (r.raw or {}).items() if k != "_mapping"},
        "mapped": r.mapped,
        "issues": r.issues,
        "status": r.status,
        "duplicate_client_id": str(r.duplicate_client_id) if r.duplicate_client_id else None,
        "legacy_record_id": str(r.legacy_record_id) if r.legacy_record_id else None,
    }


@router.post("/imports", status_code=201)
async def create_import(
    request: Request,
    files: list[UploadFile] = File(...),
    label: str = Form(""),
    ctx: AuthContext = Depends(get_admin),
    db: Session = Depends(get_db),
):
    if not files or len(files) > MAX_FILES:
        raise HTTPException(400, f"Envie de 1 a {MAX_FILES} arquivos por lote")
    batch = ImportBatch(label=(label or f"Importação de {now_utc():%d/%m/%Y %H:%M}")[:160], created_by=ctx.user.id, status="uploading")
    db.add(batch)
    db.flush()
    for up in files:
        info = await save_upload(up, f"imports/{batch.id}", IMPORT_TYPES)
        db.add(ImportFile(batch_id=batch.id, original_name=info["filename"], stored_path=info["stored_path"], kind=info["kind"], size=info["size"], sha256=info["sha256"]))
    batch.status = "uploaded"  # o worker pega e processa em segundo plano
    audit(db, ctx.user, "create", "import", batch.id, after={"files": [f.filename for f in files]}, request=request)
    db.commit()
    db.refresh(batch)
    return batch_out(batch, users_by_id(db))


@router.get("/imports")
def list_imports(ctx: AuthContext = Depends(get_admin), db: Session = Depends(get_db)):
    names = users_by_id(db)
    return [batch_out(b, names) for b in db.scalars(select(ImportBatch).order_by(ImportBatch.created_at.desc()).limit(100))]


@router.get("/imports/{batch_id}")
def get_import(batch_id: uuid.UUID, status: str | None = None, page: int = 1, page_size: int = 100, ctx: AuthContext = Depends(get_admin), db: Session = Depends(get_db)):
    b = get_one(db, ImportBatch, batch_id, "Importação")
    stmt = select(ImportRow).where(ImportRow.batch_id == b.id)
    if status:
        stmt = stmt.where(ImportRow.status.in_(status.split(",")))
    total = db.scalar(select(func.count()).select_from(stmt.subquery()))
    counts = dict(db.execute(select(ImportRow.status, func.count()).where(ImportRow.batch_id == b.id).group_by(ImportRow.status)).all())
    rows = db.scalars(stmt.order_by(ImportRow.id).offset((page - 1) * page_size).limit(min(page_size, 500)))
    return {**batch_out(b, users_by_id(db)), "row_counts": counts, "rows_total": total, "rows": [row_out(r) for r in rows], "fields": importer.FIELD_LABELS}


def _editable(b: ImportBatch):
    if b.status != "review":
        raise HTTPException(400, "Este lote não está em revisão")


@router.patch("/imports/{batch_id}/rows/{row_id}")
def patch_row(batch_id: uuid.UUID, row_id: int, body: RowPatch, request: Request, ctx: AuthContext = Depends(get_admin), db: Session = Depends(get_db)):
    b = get_one(db, ImportBatch, batch_id, "Importação")
    _editable(b)
    r = db.get(ImportRow, row_id)
    if r is None or r.batch_id != b.id:
        raise HTTPException(404, "Linha não encontrada")
    before = row_out(r)
    if body.mapped is not None:
        importer.reanalyze_row(db, r, body.mapped)
    if body.link_client_id:
        get_one(db, Client, body.link_client_id, "Cliente")
        r.duplicate_client_id = body.link_client_id
    if body.create_new_client:
        r.duplicate_client_id = None
    if body.status:
        if body.status not in {"approved", "rejected", "pending"}:
            raise HTTPException(400, "Status inválido")
        if body.status == "approved" and not (r.mapped.get("name") or r.duplicate_client_id):
            raise HTTPException(400, "Informe o nome do cliente ou vincule a um cliente existente antes de aprovar")
        r.status = body.status if body.status != "pending" else "ok"
    audit(db, ctx.user, "review", "import", b.id, before=before, after=row_out(r), request=request, sync=False)
    db.commit()
    return row_out(r)


@router.post("/imports/{batch_id}/approve-ok")
def approve_ok(batch_id: uuid.UUID, request: Request, ctx: AuthContext = Depends(get_admin), db: Session = Depends(get_db)):
    """Aprova de uma vez as linhas sem nenhum problema (não aprova duplicadas nem incompletas)."""
    b = get_one(db, ImportBatch, batch_id, "Importação")
    _editable(b)
    n = 0
    for r in db.scalars(select(ImportRow).where(ImportRow.batch_id == b.id, ImportRow.status == "ok")):
        r.status = "approved"
        n += 1
    audit(db, ctx.user, "review", "import", b.id, after={"approved_ok_rows": n}, request=request)
    db.commit()
    return {"approved": n}


@router.post("/imports/{batch_id}/reprocess")
def reprocess(batch_id: uuid.UUID, ctx: AuthContext = Depends(get_admin), db: Session = Depends(get_db)):
    b = get_one(db, ImportBatch, batch_id, "Importação")
    if b.status not in {"review", "failed"}:
        raise HTTPException(400, "Só é possível reprocessar lotes em revisão ou com falha")
    b.status = "uploaded"
    db.commit()
    return {"ok": True}


@router.post("/imports/{batch_id}/commit")
def commit_import(batch_id: uuid.UUID, body: ConfirmIn, request: Request, ctx: AuthContext = Depends(get_admin), db: Session = Depends(get_db)):
    b = db.scalar(select(ImportBatch).where(ImportBatch.id == batch_id).with_for_update())
    if b is None:
        raise HTTPException(404, "Importação não encontrada")
    _editable(b)
    if not body.confirm:
        raise HTTPException(400, "Confirme a importação")
    report = importer.commit_batch(db, b, ctx.user.id)
    audit(db, ctx.user, "commit", "import", b.id, after=report, request=request)
    db.commit()
    return report


@router.post("/imports/{batch_id}/revert")
def revert_import(batch_id: uuid.UUID, body: ReasonIn, request: Request, ctx: AuthContext = Depends(get_admin), db: Session = Depends(get_db)):
    b = db.scalar(select(ImportBatch).where(ImportBatch.id == batch_id).with_for_update())
    if b is None:
        raise HTTPException(404, "Importação não encontrada")
    if b.status != "committed":
        raise HTTPException(400, "Só lotes confirmados podem ser desfeitos")
    report = importer.revert_batch(db, b, ctx.user.id, body.reason)
    audit(db, ctx.user, "revert", "import", b.id, after=report, reason=body.reason, request=request)
    db.commit()
    return report


@router.get("/imports/files/{file_id}/original")
def download_original(file_id: uuid.UUID, request: Request, ctx: AuthContext = Depends(get_admin), db: Session = Depends(get_db)):
    f = get_one(db, ImportFile, file_id, "Arquivo")
    audit(db, ctx.user, "download", "import_file", f.id, request=request, sync=False)
    db.commit()
    return FileResponse(abs_path(f.stored_path), media_type=KIND_MIME.get(f.kind, "application/octet-stream"), filename=f.original_name, headers={"X-Content-Type-Options": "nosniff", "Cache-Control": "no-store"})


# ---------------------------------------------------------------- área de conferência (registros legados)
def legacy_out(r: LegacyRecord, names: dict[int, str]) -> dict:
    return {
        "id": str(r.id),
        "import_batch_id": str(r.import_batch_id),
        "client_id": str(r.client_id) if r.client_id else None,
        "client_name": r.client.full_name if r.client else None,
        "source_ref": r.source_ref,
        "client_name_raw": r.client_name_raw,
        "phone_raw": r.phone_raw,
        "document_raw": r.document_raw,
        "date_raw": r.date_raw,
        "due_date_raw": r.due_date_raw,
        "original_amount": str(r.original_amount) if r.original_amount is not None else None,
        "paid_amount": str(r.paid_amount) if r.paid_amount is not None else None,
        "amount_raw": r.amount_raw,
        "paid_raw": r.paid_raw,
        "notes": r.notes,
        "raw": {k: v for k, v in (r.raw or {}).items() if k != "_mapping"},
        "review_status": r.review_status,
        "review_notes": r.review_notes,
        "reviewed_by": names.get(r.reviewed_by) if r.reviewed_by else None,
        "reviewed_at": r.reviewed_at,
        "converted_contract_id": str(r.converted_contract_id) if r.converted_contract_id else None,
        "created_at": r.created_at,
    }


@router.get("/legacy")
def list_legacy(review_status: str | None = "pending,legal_review", client_id: uuid.UUID | None = None, page: int = 1, page_size: int = 50, ctx: AuthContext = Depends(get_admin), db: Session = Depends(get_db)):
    stmt = select(LegacyRecord).where(LegacyRecord.archived_at.is_(None))
    if review_status:
        stmt = stmt.where(LegacyRecord.review_status.in_(review_status.split(",")))
    if client_id:
        stmt = stmt.where(LegacyRecord.client_id == client_id)
    total = db.scalar(select(func.count()).select_from(stmt.subquery()))
    names = users_by_id(db)
    rows = db.scalars(stmt.order_by(LegacyRecord.created_at.desc()).offset((page - 1) * page_size).limit(min(page_size, 200)))
    return {"total": total, "items": [legacy_out(r, names) for r in rows]}


@router.post("/legacy/{rec_id}/review")
def review_legacy(rec_id: uuid.UUID, body: LegacyReviewIn, request: Request, ctx: AuthContext = Depends(get_admin), db: Session = Depends(get_db)):
    """Revisão manual/jurídica. 'validated' NÃO ativa cobrança: apenas libera o registro para que um
    administrador cadastre, se for o caso, um contrato com condições documentadas e lícitas."""
    r = get_one(db, LegacyRecord, rec_id, "Registro")
    if body.review_status not in {"pending", "legal_review", "validated", "rejected"}:
        raise HTTPException(400, "Status inválido")
    if r.review_status == "converted":
        raise HTTPException(400, "Registro já convertido em contrato")
    before = snapshot(r)
    if body.client_id:
        get_one(db, Client, body.client_id, "Cliente")
        r.client_id = body.client_id
    r.review_status = body.review_status
    r.review_notes = body.notes
    r.reviewed_by = ctx.user.id
    r.reviewed_at = now_utc()
    db.flush()
    audit(db, ctx.user, "review", "legacy", r.id, before=before, after=snapshot(r), reason=body.notes, request=request)
    db.commit()
    return legacy_out(r, users_by_id(db))


@router.post("/legacy/{rec_id}/converted")
def mark_converted(rec_id: uuid.UUID, body: LegacyConvertIn, request: Request, ctx: AuthContext = Depends(get_admin), db: Session = Depends(get_db)):
    r = get_one(db, LegacyRecord, rec_id, "Registro")
    if r.review_status != "validated":
        raise HTTPException(400, "Só registros validados podem ser vinculados a um contrato")
    k = get_one(db, Contract, body.contract_id, "Contrato")
    if r.client_id and k.client_id != r.client_id:
        raise HTTPException(400, "O contrato é de outro cliente")
    before = snapshot(r)
    r.review_status = "converted"
    r.converted_contract_id = k.id
    if k.origin == "manual":
        k.origin = "legado_validado"
    db.flush()
    audit(db, ctx.user, "convert", "legacy", r.id, before=before, after=snapshot(r), request=request)
    db.commit()
    return legacy_out(r, users_by_id(db))
