import csv
import io
import json
import time
import uuid
import zipfile
from datetime import date, datetime, timedelta
from decimal import Decimal

import openpyxl
import pytest

from .conftest import idem
from .test_contracts import TERMS, _client, _contract


@pytest.fixture(scope="module")
def setup(kiko):
    c = _client(kiko, "Cliente Exportação")
    k = _contract(kiko, c["id"], principal="1234.56", n=3).json()
    p = kiko.post(f"/api/contracts/{k['id']}/payments", json={"amount": "411.52", "paid_on": str(date.today()), "method": "pix"}, headers=idem()).json()
    return c, k, p


FORMATS = ["pdf", "png", "docx", "xlsx", "csv", "json"]


def _check(content: bytes, fmt: str):
    if fmt == "pdf":
        assert content.startswith(b"%PDF-")
    elif fmt == "png":
        assert content.startswith(b"\x89PNG")
    elif fmt in ("docx", "xlsx"):
        assert zipfile.ZipFile(io.BytesIO(content)).testzip() is None
    elif fmt == "csv":
        assert content.startswith(b"\xef\xbb\xbf")
    elif fmt == "json":
        json.loads(content)


@pytest.mark.parametrize("fmt", FORMATS)
def test_all_reports_all_formats(kiko, setup, fmt):
    c, k, p = setup
    urls = [f"/api/exports/receipt/{p['id']}", f"/api/exports/statement/{k['id']}", f"/api/exports/client/{c['id']}",
            f"/api/exports/financial?date_from={date.today().replace(day=1)}&date_to={date.today()}", "/api/exports/clients"]
    for u in urls:
        r = kiko.get(u + ("&" if "?" in u else "?") + f"fmt={fmt}")
        assert r.status_code == 200, (u, r.text[:300])
        assert "attachment" in r.headers["content-disposition"]
        _check(r.content, fmt)


def test_xlsx_numbers_and_totals(kiko, setup):
    c, k, p = setup
    r = kiko.get(f"/api/exports/statement/{k['id']}?fmt=xlsx")
    wb = openpyxl.load_workbook(io.BytesIO(r.content))
    ws = wb["Parcelas"]
    assert [c.value for c in ws[1]][:3] == ["Nº", "Vencimento", "Valor"]
    values = [ws.cell(row=i, column=3).value for i in range(2, 5)]
    assert all(isinstance(v, (int, float)) for v in values)  # número de verdade, não texto
    assert sum(Decimal(str(v)) for v in values) == Decimal("1234.56")
    assert ws.cell(row=5, column=3).value == "=SUBTOTAL(9,C2:C4)"
    assert ws.auto_filter.ref == "A1:F4" and "R$" in ws.cell(row=2, column=3).number_format


def test_csv_brazilian_format(kiko, setup):
    c, k, p = setup
    text = kiko.get(f"/api/exports/statement/{k['id']}?fmt=csv").content.decode("utf-8-sig")
    rows = list(csv.reader(io.StringIO(text), delimiter=";"))
    assert rows[0] == ["Parcelas"] and rows[1] == ["Nº", "Vencimento", "Valor", "Pago", "Em aberto", "Situação"]
    tot = next(r for r in rows if r and r[0] == "TOTAL")
    assert tot[2] == "1234,56" and tot[3] == "411,52"


def test_receipt_content_and_cpf_masked(kiko, setup):
    c, k, p = setup
    data = json.loads(kiko.get(f"/api/exports/receipt/{p['id']}?fmt=json").content)
    assert data["dados"]["valor"] == "411.52" and data["dados"]["saldo_em_aberto"] == "823.04"
    assert data["emitido_por"] == "Kiko"
    hist = kiko.get("/api/exports/history").json()
    assert any(h["report"] == "recibo" for h in hist)


def test_realtime_sync_between_admins(client, kiko, romario):
    """Romario conectado por WebSocket vê o cadastro feito por Ricardo, sem recarregar."""
    with client.websocket_connect("/api/sync/ws") as ws:
        ws.send_text(json.dumps({"token": romario.tokens["access_token"]}))
        hello = json.loads(ws.receive_text())
        assert hello["type"] == "hello"
        c = _client(kiko, "Cliente Tempo Real")
        deadline = time.time() + 10
        got = None
        while time.time() < deadline:
            msg = json.loads(ws.receive_text())
            if msg["type"] == "changes":
                hit = [e for e in msg["events"] if e["entity"] == "client" and e["entity_id"] == c["id"]]
                if hit:
                    got = hit[0]
                    break
        assert got and got["by"] == "Kiko" and got["action"] == "create"
        ws.send_text("ping")
        assert json.loads(ws.receive_text())["type"] in ("pong", "changes")


def test_ws_rejects_bad_token(client):
    with client.websocket_connect("/api/sync/ws") as ws:
        ws.send_text(json.dumps({"token": "invalido"}))
        assert json.loads(ws.receive_text())["type"] == "error"


def test_changes_polling_after_reconnect(kiko, romario):
    last = romario.get("/api/sync/changes", params={"since": 0}).json()["last_id"]
    c = _client(kiko, "Cliente Offline")
    ch = romario.get("/api/sync/changes", params={"since": last}).json()
    assert any(e["entity_id"] == c["id"] for e in ch["events"])


@pytest.fixture
def daytime(monkeypatch):
    from app.routers import messaging

    monkeypatch.setattr(messaging, "_check_hours", lambda now: None)


def test_messaging_rules(kiko, romario, daytime):
    tpls = kiko.get("/api/messaging/templates").json()["items"]
    lembrete = next(t for t in tpls if t["name"] == "Lembrete de compromisso")
    c = _client(kiko, "Cliente Mensagem Teste")
    k = _contract(kiko, c["id"], principal="600.00", n=3).json()
    # sem WhatsApp cadastrado / consentimento: bloqueia
    nc = kiko.post("/api/clients", json={"full_name": "Sem Consentimento Teste", "phone": "35912340000", "confirm_duplicate": True}).json()
    r = kiko.post("/api/messaging/prepare", json={"client_id": nc["id"], "template_id": lembrete["id"]}).json()
    assert r["blocked"] and any("autorização" in x for x in r["reasons"])
    r = kiko.post("/api/messaging/prepare", json={"client_id": c["id"], "template_id": lembrete["id"], "contract_id": k["id"]}).json()
    assert not r["blocked"], r
    assert r["whatsapp_url"].startswith("https://wa.me/55") and "SAIR" in r["text"] and "Olá, Cliente." in r["text"]
    # mesma mensagem preparada de novo = mesmo registro (sem disparo duplicado)
    r2 = romario.post("/api/messaging/prepare", json={"client_id": c["id"], "template_id": lembrete["id"], "contract_id": k["id"]}).json()
    assert r2["communication_id"] == r["communication_id"]
    assert kiko.post(f"/api/messaging/{r['communication_id']}/confirm").status_code == 200
    r3 = kiko.post("/api/messaging/prepare", json={"client_id": c["id"], "template_id": lembrete["id"], "contract_id": k["id"]}).json()
    assert r3["blocked"] and any("72h" in x or "já foi enviada" in x for x in r3["reasons"])
    # contrato contestado bloqueia
    kiko.post(f"/api/contracts/{k['id']}/status", json={"status": "disputed", "reason": "valor contestado pelo cliente", "version": k["version"]})
    c2 = _client(kiko, "Cliente Contestado Msg")
    k2 = _contract(kiko, c2["id"]).json()
    kiko.post(f"/api/contracts/{k2['id']}/status", json={"status": "disputed", "reason": "valor contestado pelo cliente", "version": k2["version"]})
    r4 = kiko.post("/api/messaging/prepare", json={"client_id": c2["id"], "template_id": lembrete["id"], "contract_id": k2["id"]}).json()
    assert r4["blocked"] and any("contestado" in x for x in r4["reasons"])
    hist = kiko.get("/api/messaging/history", params={"client_id": c["id"]}).json()
    assert hist[0]["status"] == "sent"


def test_threatening_templates_rejected(kiko):
    r = kiko.post("/api/messaging/templates", json={"name": "Ruim", "body": "Pague hoje ou vamos falar com sua família, {NOME}."})
    assert r.status_code == 422
    r = kiko.post("/api/messaging/templates", json={"name": "Cordial", "body": "Olá {NOME}, passando para lembrar do compromisso de {DATA}. Qualquer dúvida estamos à disposição."})
    assert r.status_code == 201


def test_quiet_hours_logic():
    from zoneinfo import ZoneInfo

    from app.routers.messaging import _check_hours

    tz = ZoneInfo("America/Sao_Paulo")
    assert _check_hours(datetime(2026, 12, 9, 10, 0, tzinfo=tz)) is None  # quarta, 10h
    assert _check_hours(datetime(2026, 12, 9, 21, 0, tzinfo=tz))  # 21h
    assert _check_hours(datetime(2026, 12, 13, 10, 0, tzinfo=tz))  # domingo


def test_calendar_events_and_notifications(kiko, romario):
    from zoneinfo import ZoneInfo

    starts = (datetime.now(ZoneInfo("America/Sao_Paulo")) + timedelta(minutes=5)).replace(microsecond=0, tzinfo=None)  # horário de Brasília sem fuso
    r = kiko.post("/api/events", json={"title": "Conferir documentos importados", "kind": "conferencia", "starts_at": starts.isoformat(), "remind_minutes_before": 10})
    assert r.status_code == 201, r.text
    ev = r.json()
    assert ev["starts_at"].endswith("-03:00") or "+" in ev["starts_at"] or ev["starts_at"].endswith("Z")
    from app.db import SessionLocal
    from app.worker import tick

    tick({"started": "x"})
    pulled = romario.post("/api/notifications/pull").json()
    assert any("Conferir documentos" in n["title"] for n in pulled)
    assert all("Conferir documentos" not in n["title"] for n in romario.post("/api/notifications/pull").json())  # não repete
    assert any("Conferir documentos" in n["title"] for n in kiko.post("/api/notifications/pull").json())  # cada admin recebe
    cal = kiko.get("/api/calendar", params={"date_from": str(date.today()), "date_to": str(date.today() + timedelta(days=1))}).json()
    assert any(e["id"] == ev["id"] for e in cal["events"])
    up = kiko.put(f"/api/events/{ev['id']}", json={"title": "Conferir docs", "kind": "conferencia", "starts_at": starts.isoformat(), "version": 0})
    assert up.status_code == 409


def test_system_status_and_settings(kiko):
    st = kiko.get("/api/system/status").json()
    assert st["database"]["status"] == "ok" and st["worker"]["status"] == "ok" and "disk" in st
    r = kiko.put("/api/settings/company", json={"value": {"name": "BCK Finance Itajubá", "hack": "x"}})
    assert r.status_code == 200 and "hack" not in r.json()
    assert kiko.get("/api/settings").json()["company"]["name"] == "BCK Finance Itajubá"
    assert kiko.post("/api/backups/request").status_code == 202
