import uuid
from datetime import date, datetime
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..core import AuthContext, get_admin, get_one, mask_cpf, users_by_id
from ..db import get_db
from ..finance import FREQUENCIES, brl
from ..models import AppSetting, Client, Contract, ExportLog, Installment, Payment
from ..services.exporter import RENDERERS, Report, Section, Table
from .contracts import STATUS_LABEL, contract_totals, today_sp

router = APIRouter(prefix="/api/exports", tags=["exportação"])

METHOD_LABEL = {"pix": "Pix", "dinheiro": "Dinheiro", "transferencia": "Transferência", "boleto": "Boleto", "cartao": "Cartão", "outro": "Outro"}


def _company(db: Session) -> dict:
    s = db.get(AppSetting, "company")
    base = {"name": "BCK Finance", "document": "", "phone": "", "receipt_footer": "Documento emitido pelo sistema BCK Finance."}
    return {**base, **((s.value or {}) if s else {})}


def _base(db: Session, ctx: AuthContext, slug: str, title: str, subtitle: str, sections, data) -> Report:
    c = _company(db)
    return Report(
        slug=slug,
        title=title,
        subtitle=subtitle,
        issued_by=ctx.user.nickname or ctx.user.full_name,
        issued_at=datetime.now(get_settings().tz).replace(tzinfo=None),
        company=c["name"] + (f" · {c['document']}" if c.get("document") else ""),
        footer=c.get("receipt_footer") or "",
        sections=sections,
        data=data,
    )


def _respond(db: Session, ctx: AuthContext, report: Report, fmt: str, params: dict) -> Response:
    if fmt not in RENDERERS:
        raise HTTPException(400, f"Formato inválido. Use: {', '.join(RENDERERS)}")
    fn, mime = RENDERERS[fmt]
    content = fn(report)
    db.add(ExportLog(user_id=ctx.user.id, report=report.slug.split("-")[0], fmt=fmt, params=params))
    db.commit()
    return Response(
        content,
        media_type=mime,
        headers={"Content-Disposition": f'attachment; filename="{report.filename(fmt)}"', "Cache-Control": "no-store"},
    )


# ---------------------------------------------------------------- recibo
@router.get("/receipt/{payment_id}")
def receipt(payment_id: uuid.UUID, fmt: str = "pdf", ctx: AuthContext = Depends(get_admin), db: Session = Depends(get_db)):
    p = get_one(db, Payment, payment_id, "Pagamento")
    k, c = p.contract, p.contract.client
    names = users_by_id(db)
    t = contract_totals(db, k)
    status = "ESTORNADO" if p.reversed_at else "PAGO"
    pairs = [
        ("Recibo nº", f"{p.receipt_number:06d}"),
        ("Situação", status),
        ("Recebemos de", c.full_name),
        ("CPF", mask_cpf(c.cpf) or "—"),
        ("Valor", brl(p.amount)),
        ("Data do pagamento", p.paid_on.strftime("%d/%m/%Y")),
        ("Forma", METHOD_LABEL.get(p.method, p.method)),
        ("Referente a", f"Contrato nº {k.number} — " + ", ".join(f"parcela {a.installment.number}" for a in p.allocations)),
        ("Saldo em aberto após este pagamento", brl(t["open_total"])),
        ("Registrado por", names.get(p.created_by, "—")),
    ]
    if p.reversed_at:
        pairs.append(("Motivo do estorno", p.reversal_reason or ""))
    sections = [Section("Comprovante de pagamento", pairs=pairs, note="Este recibo comprova apenas o valor aqui registrado. Guarde-o junto ao seu comprovante bancário.")]
    data = {"recibo": p.receipt_number, "situacao": status, "cliente": c.full_name, "valor": p.amount, "data": p.paid_on, "forma": p.method, "contrato": k.number, "parcelas": [{"numero": a.installment.number, "valor": a.amount} for a in p.allocations], "saldo_em_aberto": t["open_total"]}
    rep = _base(db, ctx, f"recibo-{p.receipt_number:06d}", f"Recibo nº {p.receipt_number:06d}", f"{c.full_name} · {brl(p.amount)} · {p.paid_on:%d/%m/%Y}", sections, data)
    return _respond(db, ctx, rep, fmt, {"payment_id": str(p.id)})


# ---------------------------------------------------------------- extrato do contrato
@router.get("/statement/{contract_id}")
def statement(contract_id: uuid.UUID, fmt: str = "pdf", ctx: AuthContext = Depends(get_admin), db: Session = Depends(get_db)):
    k = get_one(db, Contract, contract_id, "Contrato")
    c = k.client
    t = contract_totals(db, k)
    today = today_sp()
    inst_rows = []
    for i in k.installments:
        st = "Paga" if i.status == "paid" else ("Parcial" if i.status == "partial" else "Em aberto")
        if i.status != "paid" and i.due_date < today and k.status == "active":
            st += " (vencida)"
        inst_rows.append([i.number, i.due_date, i.amount, i.paid_amount, i.amount - i.paid_amount, st])
    pays = db.scalars(select(Payment).where(Payment.contract_id == k.id).order_by(Payment.paid_on))
    pay_rows = [[f"{p.receipt_number:06d}", p.paid_on, METHOD_LABEL.get(p.method, p.method), p.amount if not p.reversed_at else Decimal("0.00"), "Estornado: " + (p.reversal_reason or "") if p.reversed_at else "Válido"] for p in pays]
    sections = [
        Section(
            "Dados do contrato",
            pairs=[
                ("Cliente", c.full_name),
                ("Situação", STATUS_LABEL.get(k.status, k.status)),
                ("Valor contratado", brl(k.principal)),
                ("Juros", "Sem juros" if k.interest_mode == "none" else f"Simples, {k.monthly_rate}% a.m. (conforme contrato)"),
                ("Total do contrato", brl(k.total_due)),
                ("Pago", brl(t["paid_total"])),
                ("Em aberto", brl(t["open_total"])),
                ("Parcelas", f"{k.installments_count} ({FREQUENCIES.get(k.frequency, k.frequency).lower()})"),
                ("Data do contrato", k.start_date.strftime("%d/%m/%Y")),
            ],
        ),
        Section("Parcelas", table=Table("Parcelas", ["Nº", "Vencimento", "Valor", "Pago", "Em aberto", "Situação"], inst_rows, money_cols={2, 3, 4}, total_cols={2, 3, 4})),
        Section("Pagamentos", table=Table("Pagamentos", ["Recibo", "Data", "Forma", "Valor", "Situação"], pay_rows, money_cols={3}, total_cols={3})),
        Section("Condições contratuais registradas", note=k.terms or "—"),
    ]
    data = {"contrato": k.number, "cliente": c.full_name, "situacao": k.status, "valor_contratado": k.principal, "total": k.total_due, "pago": t["paid_total"], "em_aberto": t["open_total"], "parcelas": [dict(zip(["numero", "vencimento", "valor", "pago", "em_aberto", "situacao"], r)) for r in inst_rows], "pagamentos": [dict(zip(["recibo", "data", "forma", "valor", "situacao"], r)) for r in pay_rows]}
    rep = _base(db, ctx, f"extrato-contrato-{k.number}", f"Extrato do contrato nº {k.number}", c.full_name, sections, data)
    return _respond(db, ctx, rep, fmt, {"contract_id": str(k.id)})


# ---------------------------------------------------------------- ficha do cliente
@router.get("/client/{client_id}")
def client_sheet(client_id: uuid.UUID, fmt: str = "pdf", ctx: AuthContext = Depends(get_admin), db: Session = Depends(get_db)):
    c = get_one(db, Client, client_id, "Cliente")
    names = users_by_id(db)
    ks = list(db.scalars(select(Contract).where(Contract.client_id == c.id).order_by(Contract.number)))
    krows = []
    for k in ks:
        t = contract_totals(db, k)
        krows.append([k.number, k.start_date, STATUS_LABEL.get(k.status, k.status), k.total_due, t["paid_total"], t["open_total"]])
    sections = [
        Section(
            "Dados cadastrais",
            pairs=[
                ("Nome", c.full_name),
                ("CPF", mask_cpf(c.cpf) or "—"),
                ("Telefone", c.phone or "—"),
                ("WhatsApp", c.whatsapp or "—"),
                ("E-mail", c.email or "—"),
                ("Endereço", c.address or "—"),
                ("Cadastrado em", c.created_at.astimezone(get_settings().tz).strftime("%d/%m/%Y")),
                ("Cadastrado por", names.get(c.created_by, "—")),
                ("Autorização para mensagens", ("Sim — " + (c.consent_source or "")) if c.whatsapp_consent else "Não"),
            ],
        ),
        Section("Contratos", table=Table("Contratos", ["Nº", "Data", "Situação", "Total", "Pago", "Em aberto"], krows, money_cols={3, 4, 5}, total_cols={3, 4, 5})),
    ]
    if c.notes:
        sections.append(Section("Observações", note=c.notes))
    data = {"cliente": {"nome": c.full_name, "cpf_mascarado": mask_cpf(c.cpf), "telefone": c.phone, "whatsapp": c.whatsapp, "email": c.email, "endereco": c.address}, "contratos": [dict(zip(["numero", "data", "situacao", "total", "pago", "em_aberto"], r)) for r in krows]}
    rep = _base(db, ctx, "ficha-cliente", "Ficha do cliente", c.full_name, sections, data)
    return _respond(db, ctx, rep, fmt, {"client_id": str(c.id)})


# ---------------------------------------------------------------- relatório financeiro do período
@router.get("/financial")
def financial(date_from: date, date_to: date, fmt: str = "pdf", ctx: AuthContext = Depends(get_admin), db: Session = Depends(get_db)):
    if date_to < date_from:
        raise HTTPException(400, "Período inválido")
    pays = db.execute(
        select(Payment, Contract, Client)
        .join(Contract, Payment.contract_id == Contract.id)
        .join(Client, Contract.client_id == Client.id)
        .where(Payment.paid_on >= date_from, Payment.paid_on <= date_to, Payment.reversed_at.is_(None))
        .order_by(Payment.paid_on, Payment.receipt_number)
    ).all()
    pay_rows = [[p.paid_on, f"{p.receipt_number:06d}", c.full_name, k.number, METHOD_LABEL.get(p.method, p.method), p.amount] for p, k, c in pays]
    due = db.execute(
        select(Installment, Contract, Client)
        .join(Contract, Installment.contract_id == Contract.id)
        .join(Client, Contract.client_id == Client.id)
        .where(Contract.status == "active", Installment.paid_amount < Installment.amount, Installment.due_date >= date_from, Installment.due_date <= date_to)
        .order_by(Installment.due_date)
    ).all()
    due_rows = [[i.due_date, c.full_name, k.number, i.number, i.amount - i.paid_amount] for i, k, c in due]
    by_method = db.execute(
        select(Payment.method, func.count(), func.sum(Payment.amount)).where(Payment.paid_on >= date_from, Payment.paid_on <= date_to, Payment.reversed_at.is_(None)).group_by(Payment.method)
    ).all()
    total = sum((r[5] for r in pay_rows), Decimal("0.00"))
    sections = [
        Section("Resumo", pairs=[("Período", f"{date_from:%d/%m/%Y} a {date_to:%d/%m/%Y}"), ("Total recebido", brl(total)), ("Pagamentos", str(len(pay_rows))), ("Previsto em aberto no período", brl(sum((r[4] for r in due_rows), Decimal("0.00"))))]),
        Section("Por forma de pagamento", table=Table("Por forma", ["Forma", "Qtd.", "Total"], [[METHOD_LABEL.get(m, m), n, t] for m, n, t in by_method], money_cols={2}, total_cols={2})),
        Section("Recebimentos", table=Table("Recebimentos", ["Data", "Recibo", "Cliente", "Contrato", "Forma", "Valor"], pay_rows, money_cols={5}, total_cols={5})),
        Section("Previstos em aberto", table=Table("Previstos", ["Vencimento", "Cliente", "Contrato", "Parcela", "Em aberto"], due_rows, money_cols={4}, total_cols={4})),
    ]
    data = {"periodo": {"de": date_from, "ate": date_to}, "total_recebido": total, "recebimentos": [dict(zip(["data", "recibo", "cliente", "contrato", "forma", "valor"], r)) for r in pay_rows], "previstos": [dict(zip(["vencimento", "cliente", "contrato", "parcela", "em_aberto"], r)) for r in due_rows]}
    rep = _base(db, ctx, "relatorio-financeiro", "Relatório financeiro", f"{date_from:%d/%m/%Y} a {date_to:%d/%m/%Y}", sections, data)
    return _respond(db, ctx, rep, fmt, {"from": str(date_from), "to": str(date_to)})


# ---------------------------------------------------------------- lista de clientes (dados mínimos)
@router.get("/clients")
def clients_list(fmt: str = "xlsx", ctx: AuthContext = Depends(get_admin), db: Session = Depends(get_db)):
    rows = []
    for c in db.scalars(select(Client).where(Client.archived_at.is_(None)).order_by(Client.name_search)):
        rows.append([c.full_name, c.phone or "", "Sim" if c.whatsapp_consent and not c.msg_opt_out else "Não", c.created_at.astimezone(get_settings().tz).date()])
    sections = [Section("Clientes ativos", table=Table("Clientes", ["Nome", "Telefone", "Aceita mensagens", "Cadastro"], rows))]
    data = {"clientes": [dict(zip(["nome", "telefone", "aceita_mensagens", "cadastro"], r)) for r in rows]}
    rep = _base(db, ctx, "clientes", "Clientes ativos", f"{len(rows)} clientes — CPF e endereço omitidos (minimização de dados)", sections, data)
    return _respond(db, ctx, rep, fmt, {})
