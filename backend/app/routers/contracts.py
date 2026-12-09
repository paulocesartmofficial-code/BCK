import uuid
from datetime import date, datetime
from decimal import Decimal

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..config import get_settings
from ..core import AuthContext, audit, check_version, get_admin, get_one, now_utc, snapshot, users_by_id
from ..db import get_db
from ..finance import FREQUENCIES, MoneyError, allocate, plan_contract, to_money
from ..models import Client, Contract, Document, Installment, Payment, PaymentAllocation

router = APIRouter(prefix="/api", tags=["contratos e pagamentos"])

ACTIVE_LIKE = {"active", "disputed", "legal_review"}
STATUS_LABEL = {
    "active": "Ativo",
    "settled": "Quitado",
    "cancelled": "Cancelado",
    "legal_review": "Em conferência jurídica",
    "disputed": "Contestado",
}


def today_sp() -> date:
    return datetime.now(get_settings().tz).date()


def money_field(v):
    try:
        return to_money(v)
    except MoneyError as e:
        raise ValueError(str(e)) from e


class ContractIn(BaseModel):
    client_id: uuid.UUID
    principal: str
    interest_mode: str = "none"
    monthly_rate: str = "0"
    installments_count: int = Field(ge=1, le=120)
    frequency: str = "monthly"
    start_date: date
    first_due_date: date
    terms: str = Field(min_length=10, max_length=20000, description="Condições contratuais documentadas")

    _p = field_validator("principal")(lambda cls, v: str(money_field(v)))

    @field_validator("interest_mode")
    @classmethod
    def _mode(cls, v):
        if v not in {"none", "simple_monthly"}:
            raise ValueError("modo de juros inválido (use 'none' ou 'simple_monthly')")
        return v

    @field_validator("frequency")
    @classmethod
    def _freq(cls, v):
        if v not in FREQUENCIES:
            raise ValueError("frequência inválida")
        return v

    @field_validator("monthly_rate")
    @classmethod
    def _rate(cls, v):
        try:
            d = Decimal(str(v))
        except Exception as e:
            raise ValueError("taxa inválida") from e
        if d < 0 or d > 100:
            raise ValueError("taxa inválida")
        return str(d.quantize(Decimal("0.0001")))


class StatusIn(BaseModel):
    status: str
    reason: str = Field(min_length=5, max_length=2000)
    version: int | None = None


class TermsIn(BaseModel):
    terms: str = Field(min_length=10, max_length=20000)
    reason: str = Field(min_length=5, max_length=2000)
    version: int | None = None


class PaymentIn(BaseModel):
    amount: str
    paid_on: date
    method: str = Field("pix", max_length=30)
    notes: str | None = Field(None, max_length=2000)

    _a = field_validator("amount")(lambda cls, v: str(money_field(v)))

    @field_validator("method")
    @classmethod
    def _method(cls, v):
        if v not in {"pix", "dinheiro", "transferencia", "boleto", "cartao", "outro"}:
            raise ValueError("forma de pagamento inválida")
        return v


class ReverseIn(BaseModel):
    reason: str = Field(min_length=5, max_length=2000)


def _plan(body: ContractIn):
    s = get_settings()
    try:
        return plan_contract(
            principal=Decimal(body.principal),
            monthly_rate=Decimal(body.monthly_rate),
            count=body.installments_count,
            frequency=body.frequency,
            start=body.start_date,
            first_due=body.first_due_date,
            legal_cap=s.legal_max_monthly_rate,
            interest_mode=body.interest_mode,
        )
    except ValueError as e:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(e)) from e


def installment_out(i: Installment, today: date) -> dict:
    st = i.status
    if st != "paid" and i.due_date < today:
        st = "overdue" if st == "open" else "partial_overdue"
    return {
        "id": str(i.id),
        "number": i.number,
        "due_date": i.due_date,
        "amount": str(i.amount),
        "paid_amount": str(i.paid_amount),
        "open_amount": str(i.open_amount),
        "status": st,
    }


def contract_totals(db: Session, k: Contract) -> dict:
    paid, total = db.execute(
        select(func.coalesce(func.sum(Installment.paid_amount), 0), func.coalesce(func.sum(Installment.amount), 0)).where(Installment.contract_id == k.id)
    ).one()
    nxt = db.scalar(
        select(Installment).where(Installment.contract_id == k.id, Installment.paid_amount < Installment.amount).order_by(Installment.number).limit(1)
    )
    return {"paid_total": paid, "open_total": total - paid, "next": nxt}


def contract_summary(db: Session, k: Contract, names: dict[int, str]) -> dict:
    t = contract_totals(db, k)
    nxt = t["next"]
    return {
        "id": str(k.id),
        "number": k.number,
        "client_id": str(k.client_id),
        "client_name": k.client.full_name,
        "principal": str(k.principal),
        "interest_mode": k.interest_mode,
        "monthly_rate": str(k.monthly_rate),
        "total_due": str(k.total_due),
        "paid_total": str(t["paid_total"]),
        "open_total": str(t["open_total"]),
        "installments_count": k.installments_count,
        "frequency": k.frequency,
        "frequency_label": FREQUENCIES.get(k.frequency, k.frequency),
        "start_date": k.start_date,
        "first_due_date": k.first_due_date,
        "next_due_date": nxt.due_date if nxt else None,
        "next_due_amount": str(nxt.open_amount) if nxt else None,
        "status": k.status,
        "status_label": STATUS_LABEL.get(k.status, k.status),
        "status_reason": k.status_reason,
        "origin": k.origin,
        "created_by": names.get(k.created_by),
        "created_at": k.created_at,
        "updated_at": k.updated_at,
        "version": k.version,
    }


@router.post("/contracts/preview")
def preview(body: ContractIn, ctx: AuthContext = Depends(get_admin)):
    p = _plan(body)
    s = get_settings()
    return {
        "total_due": str(p.total_due),
        "interest_total": str(p.interest_total),
        "months": str(p.months),
        "monthly_rate": str(p.effective_monthly_rate),
        "legal_cap": str(s.legal_max_monthly_rate),
        "over_legal_cap": p.over_legal_cap,
        "warning": (
            f"A taxa informada ({p.effective_monthly_rate}% a.m.) está acima do teto configurado "
            f"({s.legal_max_monthly_rate}% a.m.). O contrato será salvo em CONFERÊNCIA JURÍDICA, sem lembretes nem mensagens."
            if p.over_legal_cap
            else None
        ),
        "installments": [{"number": n, "due_date": d, "amount": str(a)} for n, d, a in p.installments],
    }


@router.post("/contracts", status_code=201)
def create_contract(
    body: ContractIn,
    request: Request,
    idempotency_key: str | None = Header(None, alias="Idempotency-Key", max_length=80),
    ctx: AuthContext = Depends(get_admin),
    db: Session = Depends(get_db),
):
    if not idempotency_key:
        raise HTTPException(400, "Cabeçalho Idempotency-Key obrigatório")
    existing = db.scalar(select(Contract).where(Contract.idempotency_key == idempotency_key))
    if existing:
        return contract_detail(existing.id, ctx, db)
    client = get_one(db, Client, body.client_id, "Cliente")
    if client.archived_at:
        raise HTTPException(400, "Cliente arquivado")
    p = _plan(body)
    k = Contract(
        client_id=client.id,
        principal=Decimal(body.principal),
        interest_mode=body.interest_mode if p.effective_monthly_rate > 0 else "none",
        monthly_rate=p.effective_monthly_rate,
        total_due=p.total_due,
        installments_count=body.installments_count,
        frequency=body.frequency,
        start_date=body.start_date,
        first_due_date=body.first_due_date,
        terms=body.terms,
        status="legal_review" if p.over_legal_cap else "active",
        status_reason="Taxa acima do teto legal configurado" if p.over_legal_cap else None,
        idempotency_key=idempotency_key,
        created_by=ctx.user.id,
        updated_by=ctx.user.id,
    )
    db.add(k)
    db.flush()
    for n, d, a in p.installments:
        db.add(Installment(contract_id=k.id, number=n, due_date=d, amount=a, paid_amount=Decimal("0.00")))
    audit(db, ctx.user, "create", "contract", k.id, after=snapshot(k), request=request)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        existing = db.scalar(select(Contract).where(Contract.idempotency_key == idempotency_key))
        if existing:
            return contract_detail(existing.id, ctx, db)
        raise
    return contract_detail(k.id, ctx, db)


@router.get("/contracts")
def list_contracts(
    status_: str | None = Query(None, alias="status"),
    client_id: uuid.UUID | None = None,
    page: int = 1,
    page_size: int = 30,
    ctx: AuthContext = Depends(get_admin),
    db: Session = Depends(get_db),
):
    page_size = max(1, min(page_size, 100))
    stmt = select(Contract)
    if status_:
        stmt = stmt.where(Contract.status.in_(status_.split(",")))
    if client_id:
        stmt = stmt.where(Contract.client_id == client_id)
    total = db.scalar(select(func.count()).select_from(stmt.subquery()))
    rows = db.scalars(stmt.order_by(Contract.number.desc()).offset((page - 1) * page_size).limit(page_size))
    names = users_by_id(db)
    return {"items": [contract_summary(db, k, names) for k in rows], "total": total, "page": page, "page_size": page_size}


@router.get("/contracts/{contract_id}")
def contract_detail(contract_id: uuid.UUID, ctx: AuthContext = Depends(get_admin), db: Session = Depends(get_db)):
    k = get_one(db, Contract, contract_id, "Contrato")
    names = users_by_id(db)
    today = today_sp()
    payments = db.scalars(select(Payment).where(Payment.contract_id == k.id).order_by(Payment.paid_on.desc(), Payment.created_at.desc()))
    docs = db.scalars(select(Document).where(Document.contract_id == k.id, Document.archived_at.is_(None)))
    from .clients import doc_out

    return {
        **contract_summary(db, k, names),
        "terms": k.terms,
        "installments": [installment_out(i, today) for i in k.installments],
        "payments": [payment_out(p, names) for p in payments],
        "documents": [doc_out(d, names) for d in docs],
        "messaging_blocked": k.status != "active",
    }


@router.put("/contracts/{contract_id}/terms")
def update_terms(contract_id: uuid.UUID, body: TermsIn, request: Request, ctx: AuthContext = Depends(get_admin), db: Session = Depends(get_db)):
    k = db.scalar(select(Contract).where(Contract.id == contract_id).with_for_update())
    if k is None:
        raise HTTPException(404, "Contrato não encontrado")
    before = snapshot(k)
    check_version(k, body.version)
    k.terms = body.terms
    k.updated_by = ctx.user.id
    db.flush()
    audit(db, ctx.user, "update_terms", "contract", k.id, before=before, after=snapshot(k), reason=body.reason, request=request)
    db.commit()
    return contract_detail(k.id, ctx, db)


ALLOWED_TRANSITIONS = {
    "active": {"disputed", "cancelled", "legal_review"},
    "disputed": {"active", "cancelled", "legal_review"},
    "legal_review": {"active", "cancelled", "disputed"},
    "settled": set(),
    "cancelled": set(),
}


@router.post("/contracts/{contract_id}/status")
def change_status(contract_id: uuid.UUID, body: StatusIn, request: Request, ctx: AuthContext = Depends(get_admin), db: Session = Depends(get_db)):
    k = db.scalar(select(Contract).where(Contract.id == contract_id).with_for_update())
    if k is None:
        raise HTTPException(404, "Contrato não encontrado")
    if body.status not in ALLOWED_TRANSITIONS.get(k.status, set()):
        raise HTTPException(400, f"Não é possível mudar de '{STATUS_LABEL.get(k.status)}' para '{STATUS_LABEL.get(body.status, body.status)}'")
    if body.status == "active" and k.monthly_rate > get_settings().legal_max_monthly_rate:
        raise HTTPException(400, "Taxa acima do teto legal configurado: o contrato não pode ser ativado. Corrija as condições.")
    before = snapshot(k)
    check_version(k, body.version)
    k.status = body.status
    k.status_reason = body.reason
    k.updated_by = ctx.user.id
    db.flush()
    audit(db, ctx.user, f"status_{body.status}", "contract", k.id, before=before, after=snapshot(k), reason=body.reason, request=request)
    db.commit()
    return contract_detail(k.id, ctx, db)


class CorrectIn(ContractIn):
    reason: str = Field(min_length=5, max_length=2000)
    version: int | None = None


@router.post("/contracts/{contract_id}/correct")
def correct_contract(contract_id: uuid.UUID, body: CorrectIn, request: Request, ctx: AuthContext = Depends(get_admin), db: Session = Depends(get_db)):
    """Correção de condições com justificativa. Só permitido enquanto não houver pagamento registrado;
    depois disso, a correção é feita cancelando e registrando novo contrato (trilha de auditoria preservada)."""
    k = db.scalar(select(Contract).where(Contract.id == contract_id).with_for_update())
    if k is None:
        raise HTTPException(404, "Contrato não encontrado")
    if k.status in {"settled", "cancelled"}:
        raise HTTPException(400, "Contrato encerrado não pode ser corrigido")
    if db.scalar(select(func.count()).select_from(Payment).where(Payment.contract_id == k.id, Payment.reversed_at.is_(None))):
        raise HTTPException(400, "Há pagamentos registrados. Estorne-os com justificativa ou cancele o contrato e registre um novo.")
    if body.client_id != k.client_id:
        raise HTTPException(400, "Não é possível trocar o cliente do contrato")
    before = snapshot(k)
    before["installments"] = [{"n": i.number, "due": str(i.due_date), "amount": str(i.amount)} for i in k.installments]
    check_version(k, body.version)
    p = _plan(body)
    old_installments = list(k.installments)
    for alloc_inst in old_installments:
        if db.scalar(select(func.count()).select_from(PaymentAllocation).where(PaymentAllocation.installment_id == alloc_inst.id)):
            raise HTTPException(400, "Há histórico de pagamentos (estornados) ligado às parcelas; cancele e registre novo contrato.")
    for i in old_installments:
        db.delete(i)
    db.flush()
    k.principal = Decimal(body.principal)
    k.interest_mode = body.interest_mode if p.effective_monthly_rate > 0 else "none"
    k.monthly_rate = p.effective_monthly_rate
    k.total_due = p.total_due
    k.installments_count = body.installments_count
    k.frequency = body.frequency
    k.start_date = body.start_date
    k.first_due_date = body.first_due_date
    k.terms = body.terms
    if p.over_legal_cap:
        k.status, k.status_reason = "legal_review", "Taxa acima do teto legal configurado"
    elif k.status == "legal_review":
        k.status, k.status_reason = "active", None
    k.updated_by = ctx.user.id
    for n, d, a in p.installments:
        db.add(Installment(contract_id=k.id, number=n, due_date=d, amount=a, paid_amount=Decimal("0.00")))
    db.flush()
    db.expire(k, ["installments"])
    audit(db, ctx.user, "correct", "contract", k.id, before=before, after=snapshot(k), reason=body.reason, request=request)
    db.commit()
    return contract_detail(k.id, ctx, db)


# ---------------------------------------------------------------- pagamentos
def payment_out(p: Payment, names: dict[int, str]) -> dict:
    return {
        "id": str(p.id),
        "contract_id": str(p.contract_id),
        "contract_number": p.contract.number,
        "client_id": str(p.contract.client_id),
        "client_name": p.contract.client.full_name,
        "amount": str(p.amount),
        "paid_on": p.paid_on,
        "method": p.method,
        "notes": p.notes,
        "receipt_number": p.receipt_number,
        "created_by": names.get(p.created_by),
        "created_at": p.created_at,
        "reversed_at": p.reversed_at,
        "reversed_by": names.get(p.reversed_by) if p.reversed_by else None,
        "reversal_reason": p.reversal_reason,
        "allocations": [{"installment_number": a.installment.number, "amount": str(a.amount)} for a in p.allocations],
    }


@router.post("/contracts/{contract_id}/payments", status_code=201)
def register_payment(
    contract_id: uuid.UUID,
    body: PaymentIn,
    request: Request,
    idempotency_key: str | None = Header(None, alias="Idempotency-Key", max_length=80),
    ctx: AuthContext = Depends(get_admin),
    db: Session = Depends(get_db),
):
    """Registra pagamento integral ou parcial. O Idempotency-Key (gerado pelo app ao abrir o formulário)
    garante que reenvio por falha de conexão NÃO duplica o pagamento."""
    if not idempotency_key or len(idempotency_key) < 8:
        raise HTTPException(400, "Cabeçalho Idempotency-Key obrigatório")
    names = users_by_id(db)

    def replay(existing: Payment):
        if existing.contract_id != contract_id or existing.amount != Decimal(body.amount) or existing.paid_on != body.paid_on:
            raise HTTPException(409, "Esta chave de idempotência já foi usada para outro pagamento")
        return payment_out(existing, names) | {"replayed": True}

    existing = db.scalar(select(Payment).where(Payment.idempotency_key == idempotency_key))
    if existing:
        return replay(existing)
    # trava o contrato: pagamentos simultâneos de dois administradores são serializados
    k = db.scalar(select(Contract).where(Contract.id == contract_id).with_for_update())
    if k is None:
        raise HTTPException(404, "Contrato não encontrado")
    if k.status not in {"active", "disputed"}:
        raise HTTPException(400, f"Contrato {STATUS_LABEL.get(k.status, k.status).lower()}: não aceita pagamentos")
    if body.paid_on > today_sp():
        raise HTTPException(422, "A data do pagamento não pode ser no futuro")
    existing = db.scalar(select(Payment).where(Payment.idempotency_key == idempotency_key))
    if existing:  # outra requisição com a mesma chave terminou enquanto esperávamos a trava
        return replay(existing)
    insts = list(db.scalars(select(Installment).where(Installment.contract_id == k.id).order_by(Installment.number).with_for_update()))
    try:
        plan = allocate(Decimal(body.amount), [(str(i.id), i.open_amount) for i in insts])
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    p = Payment(
        contract_id=k.id,
        amount=Decimal(body.amount),
        paid_on=body.paid_on,
        method=body.method,
        notes=body.notes,
        idempotency_key=idempotency_key,
        created_by=ctx.user.id,
    )
    db.add(p)
    db.flush()
    by_id = {str(i.id): i for i in insts}
    for inst_id, amt in plan:
        by_id[inst_id].paid_amount += amt
        db.add(PaymentAllocation(payment_id=p.id, installment_id=by_id[inst_id].id, amount=amt))
    if all(i.paid_amount >= i.amount for i in insts):
        k.status = "settled"
        k.status_reason = "Quitado"
        k.version += 1
    db.flush()
    db.refresh(p)
    audit(db, ctx.user, "create", "payment", p.id, after=snapshot(p), request=request)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        existing = db.scalar(select(Payment).where(Payment.idempotency_key == idempotency_key))
        if existing:
            return replay(existing)
        raise
    return payment_out(p, names)


@router.post("/payments/{payment_id}/reverse")
def reverse_payment(payment_id: uuid.UUID, body: ReverseIn, request: Request, ctx: AuthContext = Depends(get_admin), db: Session = Depends(get_db)):
    """Estorno auditável (nunca apaga): desfaz a alocação nas parcelas e registra o motivo."""
    p = get_one(db, Payment, payment_id, "Pagamento")
    k = db.scalar(select(Contract).where(Contract.id == p.contract_id).with_for_update())
    p = db.scalar(select(Payment).where(Payment.id == payment_id).with_for_update())
    if p.reversed_at:
        raise HTTPException(400, "Pagamento já estornado")
    before = snapshot(p)
    for a in p.allocations:
        inst = db.scalar(select(Installment).where(Installment.id == a.installment_id).with_for_update())
        inst.paid_amount -= a.amount
    p.reversed_at = now_utc()
    p.reversed_by = ctx.user.id
    p.reversal_reason = body.reason
    if k.status == "settled":
        k.status, k.status_reason = "active", "Reaberto por estorno de pagamento"
        k.version += 1
    db.flush()
    audit(db, ctx.user, "reverse", "payment", p.id, before=before, after=snapshot(p), reason=body.reason, request=request)
    db.commit()
    return payment_out(p, users_by_id(db))


@router.get("/payments")
def list_payments(
    date_from: date | None = None,
    date_to: date | None = None,
    include_reversed: bool = True,
    page: int = 1,
    page_size: int = 50,
    ctx: AuthContext = Depends(get_admin),
    db: Session = Depends(get_db),
):
    page_size = max(1, min(page_size, 200))
    stmt = select(Payment)
    if date_from:
        stmt = stmt.where(Payment.paid_on >= date_from)
    if date_to:
        stmt = stmt.where(Payment.paid_on <= date_to)
    if not include_reversed:
        stmt = stmt.where(Payment.reversed_at.is_(None))
    total = db.scalar(select(func.count()).select_from(stmt.subquery()))
    rows = db.scalars(stmt.order_by(Payment.paid_on.desc(), Payment.created_at.desc()).offset((page - 1) * page_size).limit(page_size))
    names = users_by_id(db)
    return {"items": [payment_out(p, names) for p in rows], "total": total, "page": page, "page_size": page_size}


@router.get("/payments/{payment_id}")
def get_payment(payment_id: uuid.UUID, ctx: AuthContext = Depends(get_admin), db: Session = Depends(get_db)):
    return payment_out(get_one(db, Payment, payment_id, "Pagamento"), users_by_id(db))


@router.get("/reconciliation")
def reconciliation(date_from: date, date_to: date, ctx: AuthContext = Depends(get_admin), db: Session = Depends(get_db)):
    """Conciliação: totais por forma de pagamento e verificação de consistência interna."""
    valid = (Payment.paid_on >= date_from, Payment.paid_on <= date_to, Payment.reversed_at.is_(None))
    by_method = db.execute(select(Payment.method, func.count(), func.sum(Payment.amount)).where(*valid).group_by(Payment.method)).all()
    total = db.scalar(select(func.coalesce(func.sum(Payment.amount), 0)).where(*valid))
    alloc_total = db.scalar(
        select(func.coalesce(func.sum(PaymentAllocation.amount), 0)).join(Payment).where(*valid)
    )
    # consistência global: soma de paid_amount das parcelas = soma das alocações de pagamentos não estornados
    inst_paid = db.scalar(select(func.coalesce(func.sum(Installment.paid_amount), 0)))
    alloc_all = db.scalar(select(func.coalesce(func.sum(PaymentAllocation.amount), 0)).join(Payment).where(Payment.reversed_at.is_(None)))
    reversed_ = db.execute(
        select(func.count(), func.coalesce(func.sum(Payment.amount), 0)).where(
            Payment.paid_on >= date_from, Payment.paid_on <= date_to, Payment.reversed_at.is_not(None)
        )
    ).one()
    return {
        "date_from": date_from,
        "date_to": date_to,
        "total_received": str(total),
        "by_method": [{"method": m, "count": c, "total": str(t)} for m, c, t in by_method],
        "reversed": {"count": reversed_[0], "total": str(reversed_[1])},
        "checks": {
            "payments_equal_allocations": total == alloc_total,
            "installments_consistent": inst_paid == alloc_all,
        },
    }
