"""Comunicação por WhatsApp — abertura MANUAL de conversa (link wa.me) com pré-visualização.

Nada é enviado automaticamente pelo servidor. O administrador vê a mensagem pronta, abre o WhatsApp
e confirma o envio. Regras aplicadas no servidor (não dá para contornar pelo app):
- precisa de consentimento registrado e o cliente não pode ter pedido para sair;
- contrato contestado, em conferência, cancelado ou quitado bloqueia mensagens sobre ele;
- horário adequado (padrão 08h–20h, seg–sáb) e intervalo mínimo entre mensagens (padrão 72h);
- proteção contra mensagem duplicada;
- modelos não podem conter linguagem de ameaça/constrangimento.
"""
import hashlib
import re
import uuid
from datetime import datetime, timedelta
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..core import AuthContext, audit, get_admin, get_one, normalize_name, now_utc, snapshot, users_by_id
from ..db import get_db
from ..finance import brl
from ..models import AppSetting, Client, Communication, Contract, Installment, MessageTemplate

router = APIRouter(prefix="/api/messaging", tags=["comunicação"])

PLACEHOLDERS = {"{NOME}", "{DATA}", "{VALOR}", "{CONTRATO}", "{EMPRESA}", "{RECIBO}"}
OPT_OUT_FOOTER = "\n\nSe preferir não receber mais mensagens por aqui, é só responder SAIR."

# Termos que indicam intimidação, exposição ou constrangimento (CDC art. 42 / boas práticas).
FORBIDDEN = [
    "ameac", "ameaç", "familia", "família", "parente", "vizinh", "patrao", "patrão", "empregador",
    "policia", "polícia", "consequencia", "consequência", "expor", "exposicao", "exposição",
    "vergonha", "constrang", "ultimo aviso", "último aviso", "cobrador", "vamos ate", "vamos até",
    "sua casa", "seu trabalho", "matar", "quebrar",
]

DEFAULT_TEMPLATES = {
    "Lembrete de compromisso": "Olá, {NOME}. Tudo bem? Estamos entrando em contato referente ao compromisso registrado para {DATA}. "
    "Caso já tenha realizado o pagamento ou precise esclarecer alguma informação, estamos à disposição.",
    "Envio de recibo": "Olá, {NOME}. Confirmamos o recebimento de {VALOR}. O recibo nº {RECIBO} está disponível. Obrigado!",
}


def template_problems(body: str) -> list[str]:
    low = normalize_name(body)
    problems = [f"termo não permitido: '{t}'" for t in FORBIDDEN if normalize_name(t) in low]
    unknown = set(re.findall(r"\{[A-Z_]+\}", body)) - PLACEHOLDERS
    if unknown:
        problems.append("campos desconhecidos: " + ", ".join(sorted(unknown)))
    return problems


class TemplateIn(BaseModel):
    name: str = Field(min_length=3, max_length=80)
    body: str = Field(min_length=10, max_length=1500)
    active: bool = True

    @field_validator("body")
    @classmethod
    def _body(cls, v):
        p = template_problems(v)
        if p:
            raise ValueError("; ".join(p))
        return v


class PrepareIn(BaseModel):
    client_id: uuid.UUID
    template_id: int
    contract_id: uuid.UUID | None = None
    receipt_number: int | None = None


def ensure_default_templates(db: Session) -> None:
    if db.scalar(select(MessageTemplate).limit(1)) is None:
        for name, body in DEFAULT_TEMPLATES.items():
            db.add(MessageTemplate(name=name, body=body))
        db.commit()


def tpl_out(t: MessageTemplate) -> dict:
    return {"id": t.id, "name": t.name, "body": t.body, "active": t.active, "updated_at": t.updated_at}


@router.get("/templates")
def list_templates(ctx: AuthContext = Depends(get_admin), db: Session = Depends(get_db)):
    ensure_default_templates(db)
    return {"placeholders": sorted(PLACEHOLDERS), "items": [tpl_out(t) for t in db.scalars(select(MessageTemplate).order_by(MessageTemplate.name))]}


@router.post("/templates", status_code=201)
def create_template(body: TemplateIn, request: Request, ctx: AuthContext = Depends(get_admin), db: Session = Depends(get_db)):
    if db.scalar(select(MessageTemplate).where(MessageTemplate.name == body.name)):
        raise HTTPException(409, "Já existe um modelo com este nome")
    t = MessageTemplate(**body.model_dump(), created_by=ctx.user.id)
    db.add(t)
    db.flush()
    audit(db, ctx.user, "create", "template", t.id, after=snapshot(t), request=request)
    db.commit()
    return tpl_out(t)


@router.put("/templates/{tpl_id}")
def update_template(tpl_id: int, body: TemplateIn, request: Request, ctx: AuthContext = Depends(get_admin), db: Session = Depends(get_db)):
    t = get_one(db, MessageTemplate, tpl_id, "Modelo")
    before = snapshot(t)
    t.name, t.body, t.active = body.name, body.body, body.active
    db.flush()
    audit(db, ctx.user, "update", "template", t.id, before=before, after=snapshot(t), request=request)
    db.commit()
    return tpl_out(t)


def company_name(db: Session) -> str:
    s = db.get(AppSetting, "company")
    return (s.value or {}).get("name", "BCK Finance") if s else "BCK Finance"


def _check_hours(now_local: datetime) -> str | None:
    s = get_settings()
    if now_local.weekday() == 6:
        return "Domingo não é um horário adequado para mensagens."
    if now_local.hour >= s.msg_quiet_start or now_local.hour < s.msg_quiet_end:
        return f"Fora do horário adequado ({s.msg_quiet_end:02d}h às {s.msg_quiet_start:02d}h)."
    return None


@router.post("/prepare")
def prepare(body: PrepareIn, request: Request, ctx: AuthContext = Depends(get_admin), db: Session = Depends(get_db)):
    s = get_settings()
    client = get_one(db, Client, body.client_id, "Cliente")
    tpl = get_one(db, MessageTemplate, body.template_id, "Modelo")
    blocks: list[str] = []
    if not tpl.active:
        blocks.append("Modelo inativo.")
    if not client.whatsapp:
        blocks.append("Cliente sem WhatsApp cadastrado.")
    if not client.whatsapp_consent:
        blocks.append("Cliente sem autorização registrada para receber mensagens.")
    if client.msg_opt_out:
        blocks.append("Cliente pediu para não receber mensagens.")
    if client.archived_at:
        blocks.append("Cliente arquivado.")
    contract = None
    due_text, value_text = "", ""
    if body.contract_id:
        contract = get_one(db, Contract, body.contract_id, "Contrato")
        if contract.client_id != client.id:
            raise HTTPException(400, "Contrato não pertence ao cliente")
        if contract.status != "active":
            blocks.append("Contrato contestado, em conferência ou encerrado: mensagens sobre ele estão bloqueadas.")
        nxt = db.scalar(
            select(Installment).where(Installment.contract_id == contract.id, Installment.paid_amount < Installment.amount).order_by(Installment.number).limit(1)
        )
        if nxt:
            due_text = nxt.due_date.strftime("%d/%m/%Y")
            value_text = brl(nxt.amount - nxt.paid_amount)
    elif "{DATA}" in tpl.body or "{CONTRATO}" in tpl.body:
        blocks.append("Este modelo precisa de um contrato selecionado.")
    now_local = datetime.now(s.tz)
    if (hb := _check_hours(now_local)) is not None:
        blocks.append(hb)
    last = db.scalar(
        select(Communication)
        .where(Communication.client_id == client.id, Communication.status == "sent")
        .order_by(Communication.confirmed_at.desc())
        .limit(1)
    )
    if last and last.confirmed_at and last.confirmed_at > now_utc() - timedelta(hours=s.msg_min_interval_hours):
        is_receipt = "{RECIBO}" in tpl.body
        if not is_receipt:
            blocks.append(f"Já foi enviada mensagem a este cliente nas últimas {s.msg_min_interval_hours}h.")
    text = (
        tpl.body.replace("{NOME}", client.full_name.split(" ")[0])
        .replace("{DATA}", due_text)
        .replace("{VALOR}", value_text)
        .replace("{CONTRATO}", f"nº {contract.number}" if contract else "")
        .replace("{EMPRESA}", company_name(db))
        .replace("{RECIBO}", str(body.receipt_number or ""))
    ) + OPT_OUT_FOOTER
    dedupe = hashlib.sha256(f"{client.id}|{tpl.id}|{body.contract_id}|{now_local.date()}|{body.receipt_number}".encode()).hexdigest()[:40]
    dup = db.scalar(select(Communication).where(Communication.dedupe_key == dedupe, Communication.status.in_(["prepared", "sent"])))
    if dup and dup.status == "sent":
        blocks.append("Esta mesma mensagem já foi enviada hoje.")
    result = {"text": text, "blocked": bool(blocks), "reasons": blocks, "communication_id": None, "whatsapp_url": None}
    if blocks:
        return result
    comm = dup or Communication(
        client_id=client.id,
        contract_id=body.contract_id,
        template_id=tpl.id,
        body=text,
        dedupe_key=dedupe,
        prepared_by=ctx.user.id,
    )
    if dup is None:
        db.add(comm)
        db.flush()
        audit(db, ctx.user, "prepare", "communication", comm.id, after=snapshot(comm), request=request)
        db.commit()
    phone = client.whatsapp if client.whatsapp.startswith("55") else "55" + client.whatsapp
    result.update(communication_id=str(comm.id), whatsapp_url=f"https://wa.me/{phone}?text={quote(comm.body)}")
    return result


@router.post("/{comm_id}/confirm")
def confirm(comm_id: uuid.UUID, request: Request, ctx: AuthContext = Depends(get_admin), db: Session = Depends(get_db)):
    c = get_one(db, Communication, comm_id, "Mensagem")
    if c.status != "prepared":
        raise HTTPException(400, "Mensagem já confirmada ou cancelada")
    c.status, c.confirmed_at, c.confirmed_by = "sent", now_utc(), ctx.user.id
    audit(db, ctx.user, "confirm", "communication", c.id, after=snapshot(c), request=request)
    db.commit()
    return {"ok": True}


@router.post("/{comm_id}/cancel")
def cancel(comm_id: uuid.UUID, request: Request, ctx: AuthContext = Depends(get_admin), db: Session = Depends(get_db)):
    c = get_one(db, Communication, comm_id, "Mensagem")
    if c.status != "prepared":
        raise HTTPException(400, "Mensagem já confirmada ou cancelada")
    c.status = "cancelled"
    audit(db, ctx.user, "cancel", "communication", c.id, request=request)
    db.commit()
    return {"ok": True}


@router.get("/history")
def history(client_id: uuid.UUID | None = None, limit: int = 100, ctx: AuthContext = Depends(get_admin), db: Session = Depends(get_db)):
    stmt = select(Communication, Client).join(Client)
    if client_id:
        stmt = stmt.where(Communication.client_id == client_id)
    names = users_by_id(db)
    rows = db.execute(stmt.order_by(Communication.prepared_at.desc()).limit(min(limit, 300))).all()
    return [
        {
            "id": str(m.id),
            "client_id": str(c.id),
            "client_name": c.full_name,
            "status": m.status,
            "body": m.body,
            "prepared_at": m.prepared_at,
            "prepared_by": names.get(m.prepared_by),
            "confirmed_at": m.confirmed_at,
        }
        for m, c in rows
    ]
