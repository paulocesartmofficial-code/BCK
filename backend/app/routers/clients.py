import uuid
from decimal import Decimal

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile, status
from fastapi.responses import FileResponse
from pydantic import BaseModel, EmailStr, Field, field_validator
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from ..core import (
    AuthContext,
    audit,
    check_version,
    get_admin,
    get_one,
    jsonable,
    mask_cpf,
    normalize_name,
    now_utc,
    only_digits,
    snapshot,
    users_by_id,
    valid_cpf,
)
from ..db import get_db
from ..models import Client, Communication, Contract, Document, Installment, LegacyRecord, Payment
from ..services.storage import abs_path, save_upload

router = APIRouter(prefix="/api/clients", tags=["clientes"])


class ClientIn(BaseModel):
    full_name: str = Field(min_length=3, max_length=160)
    cpf: str | None = None
    phone: str | None = Field(None, max_length=30)
    whatsapp: str | None = Field(None, max_length=30)
    email: EmailStr | None = None
    address: str | None = Field(None, max_length=500)
    notes: str | None = Field(None, max_length=4000)
    whatsapp_consent: bool = False
    consent_source: str | None = Field(None, max_length=200)
    msg_opt_out: bool = False
    confirm_duplicate: bool = False
    version: int | None = None

    @field_validator("cpf")
    @classmethod
    def _cpf(cls, v):
        if v is None or not only_digits(v):
            return None
        if not valid_cpf(v):
            raise ValueError("CPF inválido")
        return only_digits(v)

    @field_validator("phone", "whatsapp")
    @classmethod
    def _phone(cls, v):
        d = only_digits(v)
        if not d:
            return None
        if len(d) < 10 or len(d) > 13:
            raise ValueError("telefone deve ter DDD + número")
        return d

    @field_validator("full_name")
    @classmethod
    def _name(cls, v):
        return " ".join(v.split())


class ArchiveIn(BaseModel):
    reason: str = Field(min_length=3, max_length=500)


def client_out(c: Client, names: dict[int, str] | None = None, reveal_cpf: bool = False, balance: Decimal | None = None) -> dict:
    return {
        "id": str(c.id),
        "full_name": c.full_name,
        "cpf": c.cpf if reveal_cpf else mask_cpf(c.cpf),
        "has_cpf": bool(c.cpf),
        "phone": c.phone,
        "whatsapp": c.whatsapp,
        "email": c.email,
        "address": c.address,
        "notes": c.notes,
        "whatsapp_consent": c.whatsapp_consent,
        "consent_at": c.consent_at,
        "consent_source": c.consent_source,
        "msg_opt_out": c.msg_opt_out,
        "origin": c.origin,
        "created_at": c.created_at,
        "updated_at": c.updated_at,
        "created_by": (names or {}).get(c.created_by) if c.created_by else None,
        "updated_by": (names or {}).get(c.updated_by) if c.updated_by else None,
        "archived_at": c.archived_at,
        "archived_reason": c.archived_reason,
        "version": c.version,
        "open_balance": str(balance) if balance is not None else None,
    }


def find_duplicates(db: Session, name: str, cpf: str | None, phone: str | None, exclude_id=None) -> list[Client]:
    conds = [Client.name_search == normalize_name(name)]
    if cpf:
        conds.append(Client.cpf == cpf)
    if phone:
        conds.append(or_(Client.phone == phone, Client.whatsapp == phone))
    q = select(Client).where(Client.archived_at.is_(None), or_(*conds))
    if exclude_id:
        q = q.where(Client.id != exclude_id)
    return list(db.scalars(q.limit(10)))


def open_balances(db: Session, client_ids: list) -> dict:
    if not client_ids:
        return {}
    rows = db.execute(
        select(Contract.client_id, func.coalesce(func.sum(Installment.amount - Installment.paid_amount), 0))
        .join(Installment, Installment.contract_id == Contract.id)
        .where(Contract.client_id.in_(client_ids), Contract.status == "active")
        .group_by(Contract.client_id)
    )
    return {cid: bal for cid, bal in rows}


@router.get("")
def list_clients(
    q: str = "",
    archived: bool = False,
    page: int = 1,
    page_size: int = 30,
    ctx: AuthContext = Depends(get_admin),
    db: Session = Depends(get_db),
):
    page_size = max(1, min(page_size, 100))
    stmt = select(Client).where(Client.archived_at.is_not(None) if archived else Client.archived_at.is_(None))
    if q.strip():
        term = normalize_name(q)
        digits = only_digits(q)
        conds = [Client.name_search.contains(term)]
        if len(digits) >= 3:
            conds += [Client.phone.contains(digits), Client.whatsapp.contains(digits), Client.cpf.startswith(digits)]
        stmt = stmt.where(or_(*conds))
    total = db.scalar(select(func.count()).select_from(stmt.subquery()))
    rows = list(db.scalars(stmt.order_by(Client.name_search).offset((page - 1) * page_size).limit(page_size)))
    names = users_by_id(db)
    bals = open_balances(db, [c.id for c in rows])
    return {
        "items": [client_out(c, names, balance=bals.get(c.id, Decimal("0.00"))) for c in rows],
        "total": total,
        "page": page,
        "page_size": page_size,
    }


@router.post("/check-duplicates")
def check_duplicates(body: ClientIn, ctx: AuthContext = Depends(get_admin), db: Session = Depends(get_db)):
    dups = find_duplicates(db, body.full_name, body.cpf, body.phone or body.whatsapp)
    return {"duplicates": [client_out(c) for c in dups]}


@router.post("", status_code=201)
def create_client(body: ClientIn, request: Request, ctx: AuthContext = Depends(get_admin), db: Session = Depends(get_db)):
    dups = find_duplicates(db, body.full_name, body.cpf, body.phone or body.whatsapp)
    if body.cpf and any(d.cpf == body.cpf for d in dups):
        raise HTTPException(status.HTTP_409_CONFLICT, {"code": "duplicate_cpf", "message": "Já existe um cliente ativo com este CPF.", "duplicates": [client_out(d) for d in dups]})
    if dups and not body.confirm_duplicate:
        raise HTTPException(status.HTTP_409_CONFLICT, {"code": "possible_duplicate", "message": "Encontramos clientes parecidos. Confirme se é outra pessoa.", "duplicates": [client_out(d) for d in dups]})
    c = Client(
        full_name=body.full_name,
        name_search=normalize_name(body.full_name),
        cpf=body.cpf,
        phone=body.phone,
        whatsapp=body.whatsapp or body.phone,
        email=body.email,
        address=body.address,
        notes=body.notes,
        whatsapp_consent=body.whatsapp_consent,
        consent_at=now_utc() if body.whatsapp_consent else None,
        consent_source=body.consent_source if body.whatsapp_consent else None,
        msg_opt_out=body.msg_opt_out,
        created_by=ctx.user.id,
        updated_by=ctx.user.id,
    )
    db.add(c)
    db.flush()
    audit(db, ctx.user, "create", "client", c.id, after=snapshot(c), request=request)
    db.commit()
    return client_out(c, users_by_id(db), reveal_cpf=True)


@router.get("/{client_id}")
def get_client(client_id: uuid.UUID, ctx: AuthContext = Depends(get_admin), db: Session = Depends(get_db)):
    c = get_one(db, Client, client_id, "Cliente")
    names = users_by_id(db)
    contracts = list(db.scalars(select(Contract).where(Contract.client_id == c.id).order_by(Contract.created_at.desc())))
    from .contracts import contract_summary  # evita import circular

    payments = list(
        db.scalars(
            select(Payment).join(Contract).where(Contract.client_id == c.id).order_by(Payment.paid_on.desc(), Payment.created_at.desc()).limit(200)
        )
    )
    docs = list(db.scalars(select(Document).where(Document.client_id == c.id, Document.archived_at.is_(None)).order_by(Document.created_at.desc())))
    comms = list(db.scalars(select(Communication).where(Communication.client_id == c.id).order_by(Communication.prepared_at.desc()).limit(50)))
    legacy = list(db.scalars(select(LegacyRecord).where(LegacyRecord.client_id == c.id, LegacyRecord.archived_at.is_(None))))
    bal = open_balances(db, [c.id]).get(c.id, Decimal("0.00"))
    return {
        "client": client_out(c, names, reveal_cpf=True, balance=bal),
        "contracts": [contract_summary(db, k, names) for k in contracts],
        "payments": [
            {
                "id": str(p.id),
                "contract_id": str(p.contract_id),
                "contract_number": p.contract.number,
                "amount": str(p.amount),
                "paid_on": p.paid_on,
                "method": p.method,
                "receipt_number": p.receipt_number,
                "created_by": names.get(p.created_by),
                "reversed_at": p.reversed_at,
                "reversal_reason": p.reversal_reason,
            }
            for p in payments
        ],
        "documents": [doc_out(d, names) for d in docs],
        "communications": [
            {"id": str(m.id), "status": m.status, "body": m.body, "prepared_at": m.prepared_at, "confirmed_at": m.confirmed_at, "prepared_by": names.get(m.prepared_by)}
            for m in comms
        ],
        "legacy_records": len(legacy),
    }


@router.put("/{client_id}")
def update_client(client_id: uuid.UUID, body: ClientIn, request: Request, ctx: AuthContext = Depends(get_admin), db: Session = Depends(get_db)):
    c = db.scalar(select(Client).where(Client.id == client_id).with_for_update())
    if c is None:
        raise HTTPException(404, "Cliente não encontrado")
    if c.archived_at:
        raise HTTPException(400, "Cliente arquivado: desarquive antes de editar")
    before = snapshot(c)
    check_version(c, body.version)
    if body.cpf and body.cpf != c.cpf:
        if any(d.cpf == body.cpf for d in find_duplicates(db, body.full_name, body.cpf, None, exclude_id=c.id)):
            raise HTTPException(status.HTTP_409_CONFLICT, {"code": "duplicate_cpf", "message": "Já existe um cliente ativo com este CPF."})
    if body.whatsapp_consent and not c.whatsapp_consent:
        c.consent_at = now_utc()
        c.consent_source = body.consent_source
    elif not body.whatsapp_consent:
        c.consent_at = None
        c.consent_source = None
    c.full_name = body.full_name
    c.name_search = normalize_name(body.full_name)
    c.cpf = body.cpf
    c.phone = body.phone
    c.whatsapp = body.whatsapp or body.phone
    c.email = body.email
    c.address = body.address
    c.notes = body.notes
    c.whatsapp_consent = body.whatsapp_consent
    c.msg_opt_out = body.msg_opt_out
    c.updated_by = ctx.user.id
    db.flush()
    audit(db, ctx.user, "update", "client", c.id, before=before, after=snapshot(c), request=request)
    db.commit()
    return client_out(c, users_by_id(db), reveal_cpf=True)


@router.post("/{client_id}/archive")
def archive_client(client_id: uuid.UUID, body: ArchiveIn, request: Request, ctx: AuthContext = Depends(get_admin), db: Session = Depends(get_db)):
    c = get_one(db, Client, client_id, "Cliente")
    active = db.scalar(select(func.count()).select_from(Contract).where(Contract.client_id == c.id, Contract.status.in_(["active", "disputed", "legal_review"])))
    if active:
        raise HTTPException(400, "Cliente possui contratos em andamento. Encerre ou cancele antes de arquivar.")
    before = snapshot(c)
    c.archived_at = now_utc()
    c.archived_reason = body.reason
    c.version += 1
    audit(db, ctx.user, "archive", "client", c.id, before=before, after=snapshot(c), reason=body.reason, request=request)
    db.commit()
    return {"ok": True}


@router.post("/{client_id}/unarchive")
def unarchive_client(client_id: uuid.UUID, request: Request, ctx: AuthContext = Depends(get_admin), db: Session = Depends(get_db)):
    c = get_one(db, Client, client_id, "Cliente")
    if c.cpf and db.scalar(select(Client).where(Client.cpf == c.cpf, Client.archived_at.is_(None), Client.id != c.id)):
        raise HTTPException(409, "Já existe outro cliente ativo com este CPF")
    before = snapshot(c)
    c.archived_at = None
    c.archived_reason = None
    c.version += 1
    audit(db, ctx.user, "unarchive", "client", c.id, before=before, after=snapshot(c), request=request)
    db.commit()
    return {"ok": True}


@router.get("/{client_id}/export")
def export_client_data(client_id: uuid.UUID, request: Request, ctx: AuthContext = Depends(get_admin), db: Session = Depends(get_db)):
    """LGPD (direito de acesso/portabilidade): todos os dados do titular em JSON."""
    data = get_client(client_id, ctx, db)
    audit(db, ctx.user, "lgpd_export", "client", client_id, request=request, sync=False)
    db.commit()
    return jsonable(data)


# ---------------------------------------------------------------- documentos do cliente
def doc_out(d: Document, names: dict[int, str] | None = None) -> dict:
    return {
        "id": str(d.id),
        "kind": d.kind,
        "description": d.description,
        "filename": d.filename,
        "mime": d.mime,
        "size": d.size,
        "created_at": d.created_at,
        "uploaded_by": (names or {}).get(d.uploaded_by),
        "client_id": str(d.client_id) if d.client_id else None,
        "contract_id": str(d.contract_id) if d.contract_id else None,
        "payment_id": str(d.payment_id) if d.payment_id else None,
    }


DOC_TYPES = {"pdf", "png", "jpg", "webp", "docx"}


@router.post("/{client_id}/documents", status_code=201)
async def upload_document(
    client_id: uuid.UUID,
    request: Request,
    file: UploadFile = File(...),
    kind: str = Form("documento"),
    description: str = Form(""),
    contract_id: uuid.UUID | None = Form(None),
    payment_id: uuid.UUID | None = Form(None),
    ctx: AuthContext = Depends(get_admin),
    db: Session = Depends(get_db),
):
    c = get_one(db, Client, client_id, "Cliente")
    if kind not in {"documento", "comprovante", "contrato", "outro"}:
        raise HTTPException(400, "Tipo de documento inválido")
    info = await save_upload(file, "documents", DOC_TYPES)
    d = Document(
        client_id=c.id,
        contract_id=contract_id,
        payment_id=payment_id,
        kind=kind,
        description=description[:200] or None,
        filename=info["filename"],
        stored_path=info["stored_path"],
        mime=info["mime"],
        size=info["size"],
        sha256=info["sha256"],
        uploaded_by=ctx.user.id,
    )
    db.add(d)
    db.flush()
    audit(db, ctx.user, "upload", "document", d.id, after=snapshot(d), request=request)
    db.commit()
    return doc_out(d, users_by_id(db))


docs_router = APIRouter(prefix="/api/documents", tags=["documentos"])


@docs_router.get("/{doc_id}/download")
def download_document(doc_id: uuid.UUID, request: Request, ctx: AuthContext = Depends(get_admin), db: Session = Depends(get_db)):
    d = get_one(db, Document, doc_id, "Documento")
    audit(db, ctx.user, "download", "document", d.id, request=request, sync=False)
    db.commit()
    return FileResponse(
        abs_path(d.stored_path),
        media_type=d.mime,
        filename=d.filename,
        headers={"X-Content-Type-Options": "nosniff", "Cache-Control": "no-store"},
    )


@docs_router.post("/{doc_id}/archive")
def archive_document(doc_id: uuid.UUID, body: ArchiveIn, request: Request, ctx: AuthContext = Depends(get_admin), db: Session = Depends(get_db)):
    d = get_one(db, Document, doc_id, "Documento")
    d.archived_at = now_utc()
    audit(db, ctx.user, "archive", "document", d.id, reason=body.reason, request=request)
    db.commit()
    return {"ok": True}
