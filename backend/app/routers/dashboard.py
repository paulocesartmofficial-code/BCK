from datetime import date, timedelta

from fastapi import APIRouter, Depends
from sqlalchemy import extract, func, or_, select
from sqlalchemy.orm import Session

from ..core import AuthContext, get_admin, normalize_name, only_digits, users_by_id
from ..db import get_db
from ..finance import add_months
from ..models import (
    AuditLog,
    BackupRecord,
    Client,
    Contract,
    Document,
    ImportBatch,
    Installment,
    LegacyRecord,
    Payment,
)
from .contracts import today_sp

router = APIRouter(prefix="/api", tags=["painel e pesquisa"])

ACTION_LABEL = {
    "create": "cadastrou",
    "update": "editou",
    "archive": "arquivou",
    "unarchive": "desarquivou",
    "reverse": "estornou",
    "correct": "corrigiu",
    "update_terms": "alterou condições de",
    "status_disputed": "marcou como contestado",
    "status_cancelled": "cancelou",
    "status_active": "reativou",
    "status_legal_review": "enviou para conferência",
    "upload": "anexou documento em",
    "commit": "confirmou importação",
    "revert": "desfez importação",
    "review": "revisou",
}
ENTITY_LABEL = {
    "client": "cliente",
    "contract": "contrato",
    "payment": "pagamento",
    "document": "documento",
    "import": "importação",
    "legacy": "registro legado",
    "event": "compromisso",
    "template": "modelo de mensagem",
    "communication": "mensagem",
}


def _month_range(d: date) -> tuple[date, date]:
    start = d.replace(day=1)
    return start, add_months(start, 1) - timedelta(days=1)


@router.get("/dashboard")
def dashboard(date_from: date | None = None, date_to: date | None = None, ctx: AuthContext = Depends(get_admin), db: Session = Depends(get_db)):
    today = today_sp()
    if not date_from or not date_to:
        date_from, date_to = _month_range(today)
    active = Contract.status == "active"
    open_cond = Installment.paid_amount < Installment.amount
    valid_pay = Payment.reversed_at.is_(None)

    clients_total = db.scalar(select(func.count()).select_from(Client).where(Client.archived_at.is_(None)))
    receivable = db.scalar(
        select(func.coalesce(func.sum(Installment.amount - Installment.paid_amount), 0)).join(Contract).where(active, open_cond)
    )
    overdue = db.execute(
        select(func.count(), func.coalesce(func.sum(Installment.amount - Installment.paid_amount), 0))
        .join(Contract)
        .where(active, open_cond, Installment.due_date < today)
    ).one()
    received = db.scalar(
        select(func.coalesce(func.sum(Payment.amount), 0)).where(valid_pay, Payment.paid_on >= date_from, Payment.paid_on <= date_to)
    )
    expected = db.scalar(
        select(func.coalesce(func.sum(Installment.amount - Installment.paid_amount), 0))
        .join(Contract)
        .where(active, open_cond, Installment.due_date >= max(date_from, today), Installment.due_date <= date_to)
    )
    lent = db.scalar(
        select(func.coalesce(func.sum(Contract.principal), 0)).where(
            Contract.status.in_(["active", "settled"]), Contract.start_date >= date_from, Contract.start_date <= date_to
        )
    )
    upcoming = db.execute(
        select(Installment, Contract, Client)
        .join(Contract, Installment.contract_id == Contract.id)
        .join(Client, Contract.client_id == Client.id)
        .where(active, open_cond, Installment.due_date >= today, Installment.due_date <= today + timedelta(days=14))
        .order_by(Installment.due_date, Client.name_search)
        .limit(15)
    ).all()

    # fluxo de caixa: últimos 6 meses (recebido) + próximos 3 (previsto)
    six_ago = add_months(today.replace(day=1), -5)
    rec_rows = db.execute(
        select(extract("year", Payment.paid_on), extract("month", Payment.paid_on), func.sum(Payment.amount))
        .where(valid_pay, Payment.paid_on >= six_ago)
        .group_by(extract("year", Payment.paid_on), extract("month", Payment.paid_on))
    ).all()
    rec_map = {(int(y), int(m)): v for y, m, v in rec_rows}
    end_future = add_months(today.replace(day=1), 3) - timedelta(days=1)
    exp_rows = db.execute(
        select(extract("year", Installment.due_date), extract("month", Installment.due_date), func.sum(Installment.amount - Installment.paid_amount))
        .join(Contract)
        .where(active, open_cond, Installment.due_date >= today.replace(day=1), Installment.due_date <= end_future)
        .group_by(extract("year", Installment.due_date), extract("month", Installment.due_date))
    ).all()
    exp_map = {(int(y), int(m)): v for y, m, v in exp_rows}
    cashflow = []
    for i in range(-5, 3):
        d = add_months(today.replace(day=1), i)
        key = (d.year, d.month)
        cashflow.append(
            {
                "month": f"{d.year}-{d.month:02d}",
                "received": str(rec_map.get(key, 0)),
                "expected": str(exp_map.get(key, 0)) if i >= 0 else "0",
            }
        )

    names = users_by_id(db)
    recent = db.scalars(
        select(AuditLog).where(AuditLog.entity_type.in_(list(ENTITY_LABEL))).order_by(AuditLog.id.desc()).limit(12)
    )
    pending_review = {
        "legacy_records": db.scalar(select(func.count()).select_from(LegacyRecord).where(LegacyRecord.review_status.in_(["pending", "legal_review"]), LegacyRecord.archived_at.is_(None))),
        "contracts_legal_review": db.scalar(select(func.count()).select_from(Contract).where(Contract.status == "legal_review")),
        "contracts_disputed": db.scalar(select(func.count()).select_from(Contract).where(Contract.status == "disputed")),
        "imports_in_review": db.scalar(select(func.count()).select_from(ImportBatch).where(ImportBatch.status == "review")),
    }
    last_backup = db.scalar(select(BackupRecord).where(BackupRecord.status == "ok").order_by(BackupRecord.id.desc()).limit(1))
    prev_from, prev_to = _month_range(add_months(date_from.replace(day=1), -1))
    prev_received = db.scalar(
        select(func.coalesce(func.sum(Payment.amount), 0)).where(valid_pay, Payment.paid_on >= prev_from, Payment.paid_on <= prev_to)
    )
    return {
        "period": {"from": date_from, "to": date_to},
        "clients_total": clients_total,
        "receivable_open": str(receivable),
        "overdue_count": overdue[0],
        "overdue_amount": str(overdue[1]),
        "received_period": str(received),
        "received_previous_month": str(prev_received),
        "expected_period": str(expected),
        "lent_period": str(lent),
        "upcoming": [
            {
                "installment_id": str(i.id),
                "contract_id": str(k.id),
                "contract_number": k.number,
                "client_id": str(c.id),
                "client_name": c.full_name,
                "number": i.number,
                "of": k.installments_count,
                "due_date": i.due_date,
                "open_amount": str(i.amount - i.paid_amount),
            }
            for i, k, c in upcoming
        ],
        "cashflow": cashflow,
        "recent_activity": [
            {
                "who": names.get(a.user_id, "Sistema"),
                "action": ACTION_LABEL.get(a.action, a.action),
                "entity": ENTITY_LABEL.get(a.entity_type, a.entity_type),
                "entity_type": a.entity_type,
                "entity_id": a.entity_id,
                "reason": a.reason,
                "at": a.created_at,
            }
            for a in recent
        ],
        "pending_review": pending_review,
        "last_backup_at": last_backup.finished_at if last_backup else None,
    }


@router.get("/search")
def global_search(q: str, ctx: AuthContext = Depends(get_admin), db: Session = Depends(get_db)):
    """Pesquisa global. Retorna só o mínimo para identificar o item (CPF nunca aparece aqui)."""
    q = q.strip()
    if len(q) < 2:
        return {"clients": [], "contracts": [], "payments": [], "documents": [], "imports": []}
    term = normalize_name(q)
    digits = only_digits(q)
    cconds = [Client.name_search.contains(term)]
    if len(digits) >= 4:
        cconds += [Client.phone.contains(digits), Client.whatsapp.contains(digits), Client.cpf == digits]
    clients = db.scalars(select(Client).where(or_(*cconds)).order_by(Client.archived_at.is_not(None), Client.name_search).limit(8))
    kconds = [Client.name_search.contains(term)]
    if digits and len(digits) <= 7:
        kconds.append(Contract.number == int(digits))
    contracts = db.execute(select(Contract, Client).join(Client).where(or_(*kconds)).order_by(Contract.number.desc()).limit(8)).all()
    pconds = [Client.name_search.contains(term)]
    if digits and len(digits) <= 9:
        pconds.append(Payment.receipt_number == int(digits))
    payments = db.execute(
        select(Payment, Contract, Client).join(Contract, Payment.contract_id == Contract.id).join(Client).where(or_(*pconds)).order_by(Payment.paid_on.desc()).limit(8)
    ).all()
    documents = db.scalars(
        select(Document).where(Document.archived_at.is_(None), or_(Document.filename.ilike(f"%{q}%"), Document.description.ilike(f"%{q}%"))).limit(8)
    )
    imports = db.scalars(select(ImportBatch).where(ImportBatch.label.ilike(f"%{q}%")).order_by(ImportBatch.created_at.desc()).limit(5))
    return {
        "clients": [{"id": str(c.id), "name": c.full_name, "phone": c.phone, "archived": c.archived_at is not None} for c in clients],
        "contracts": [{"id": str(k.id), "number": k.number, "client_name": c.full_name, "status": k.status} for k, c in contracts],
        "payments": [
            {"id": str(p.id), "receipt_number": p.receipt_number, "client_name": c.full_name, "amount": str(p.amount), "paid_on": p.paid_on, "reversed": p.reversed_at is not None, "contract_id": str(k.id)}
            for p, k, c in payments
        ],
        "documents": [{"id": str(d.id), "filename": d.filename, "kind": d.kind, "client_id": str(d.client_id) if d.client_id else None} for d in documents],
        "imports": [{"id": str(b.id), "label": b.label, "status": b.status, "created_at": b.created_at} for b in imports],
    }
