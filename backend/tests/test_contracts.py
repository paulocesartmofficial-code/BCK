import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from decimal import Decimal

from fastapi.testclient import TestClient

from .conftest import idem

TERMS = "Contrato particular de mútuo assinado pelas partes em 01/12/2026, sem juros, pagamento mensal."


def _client(admin, name):
    r = admin.post("/api/clients", json={"full_name": name, "phone": "359" + str(uuid.uuid4().int)[:8], "whatsapp_consent": True, "consent_source": "teste", "confirm_duplicate": True})
    assert r.status_code == 201, r.text
    return r.json()


def _contract(admin, client_id, principal="1000.00", rate="0", n=4, **kw):
    body = {"client_id": client_id, "principal": principal, "interest_mode": "simple_monthly" if rate != "0" else "none", "monthly_rate": rate, "installments_count": n, "frequency": "monthly", "start_date": str(date.today() - timedelta(days=40)), "first_due_date": str(date.today() - timedelta(days=10)), "terms": TERMS, **kw}
    return admin.post("/api/contracts", json=body, headers=idem())


def test_preview_and_float_rejected(kiko):
    c = _client(kiko, "Cliente Preview")
    body = {"client_id": c["id"], "principal": 1000.5, "installments_count": 2, "frequency": "monthly", "start_date": "2026-01-01", "first_due_date": "2026-02-01", "terms": TERMS}
    assert kiko.post("/api/contracts/preview", json=body).status_code == 422  # float recusado
    body["principal"] = "1000.50"
    p = kiko.post("/api/contracts/preview", json=body).json()
    assert p["total_due"] == "1000.50" and [i["amount"] for i in p["installments"]] == ["500.25", "500.25"]


def test_create_idempotent(kiko):
    c = _client(kiko, "Cliente Idempotente")
    key = {"Idempotency-Key": uuid.uuid4().hex}
    body = {"client_id": c["id"], "principal": "500.00", "installments_count": 2, "frequency": "monthly", "start_date": "2026-01-01", "first_due_date": "2026-02-01", "terms": TERMS}
    r1 = kiko.post("/api/contracts", json=body, headers=key)
    r2 = kiko.post("/api/contracts", json=body, headers=key)  # reenvio por falha de rede
    assert r1.status_code == 201 and r2.json()["id"] == r1.json()["id"]
    assert kiko.get("/api/contracts", params={"client_id": c["id"]}).json()["total"] == 1


def test_rate_above_cap_goes_to_legal_review(kiko):
    c = _client(kiko, "Cliente Taxa Alta")
    r = _contract(kiko, c["id"], rate="10")
    k = r.json()
    assert k["status"] == "legal_review" and k["messaging_blocked"]
    assert kiko.post(f"/api/contracts/{k['id']}/payments", json={"amount": "10.00", "paid_on": str(date.today())}, headers=idem()).status_code == 400
    r = kiko.post(f"/api/contracts/{k['id']}/status", json={"status": "active", "reason": "tentar ativar", "version": k["version"]})
    assert r.status_code == 400  # não ativa acima do teto
    # correção com justificativa (sem pagamentos) -> volta a ativo
    body = {"client_id": c["id"], "principal": "1000.00", "interest_mode": "simple_monthly", "monthly_rate": "1.00", "installments_count": 4, "frequency": "monthly", "start_date": k["start_date"], "first_due_date": k["first_due_date"], "terms": TERMS, "reason": "Taxa corrigida conforme contrato revisado", "version": k["version"]}
    r = kiko.post(f"/api/contracts/{k['id']}/correct", json=body)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "active" and r.json()["monthly_rate"] == "1.0000"


def test_payments_partial_full_reverse_and_money_precision(kiko, romario):
    c = _client(kiko, "Cliente Pagamentos")
    k = _contract(kiko, c["id"], principal="1000.00", n=3).json()
    assert [i["amount"] for i in k["installments"]] == ["333.33", "333.33", "333.34"]
    assert k["installments"][0]["status"] == "overdue"
    p1 = romario.post(f"/api/contracts/{k['id']}/payments", json={"amount": "100.10", "paid_on": str(date.today()), "method": "pix"}, headers=idem())
    assert p1.status_code == 201, p1.text
    assert p1.json()["created_by"] == "Romario"
    det = kiko.get(f"/api/contracts/{k['id']}").json()
    assert det["installments"][0]["paid_amount"] == "100.10" and det["open_total"] == "899.90"
    # pagamento maior que o saldo é recusado
    assert kiko.post(f"/api/contracts/{k['id']}/payments", json={"amount": "900.00", "paid_on": str(date.today())}, headers=idem()).status_code == 422
    # pagamento no futuro é recusado
    assert kiko.post(f"/api/contracts/{k['id']}/payments", json={"amount": "1.00", "paid_on": str(date.today() + timedelta(days=2))}, headers=idem()).status_code == 422
    p2 = kiko.post(f"/api/contracts/{k['id']}/payments", json={"amount": "899.90", "paid_on": str(date.today()), "method": "dinheiro"}, headers=idem()).json()
    det = kiko.get(f"/api/contracts/{k['id']}").json()
    assert det["status"] == "settled" and det["open_total"] == "0.00" and det["paid_total"] == "1000.00"
    r = kiko.post(f"/api/payments/{p2['id']}/reverse", json={"reason": "Pix devolvido pelo banco"})
    assert r.status_code == 200 and r.json()["reversed_by"] == "Kiko"
    det = kiko.get(f"/api/contracts/{k['id']}").json()
    assert det["status"] == "active" and det["open_total"] == "899.90"
    assert kiko.post(f"/api/payments/{p2['id']}/reverse", json={"reason": "de novo"}).status_code == 400
    rec = kiko.get("/api/reconciliation", params={"date_from": str(date.today()), "date_to": str(date.today())}).json()
    assert rec["checks"] == {"payments_equal_allocations": True, "installments_consistent": True}
    assert rec["reversed"]["count"] >= 1


def test_payment_retry_does_not_duplicate(kiko):
    c = _client(kiko, "Cliente Reenvio")
    k = _contract(kiko, c["id"], principal="300.00", n=3).json()
    key = {"Idempotency-Key": "retry-" + uuid.uuid4().hex}
    body = {"amount": "100.00", "paid_on": str(date.today())}
    r1 = kiko.post(f"/api/contracts/{k['id']}/payments", json=body, headers=key)
    r2 = kiko.post(f"/api/contracts/{k['id']}/payments", json=body, headers=key)
    assert r1.status_code == 201 and r2.status_code == 201 and r2.json()["replayed"] and r2.json()["id"] == r1.json()["id"]
    assert kiko.get(f"/api/contracts/{k['id']}").json()["paid_total"] == "100.00"
    r3 = kiko.post(f"/api/contracts/{k['id']}/payments", json={**body, "amount": "50.00"}, headers=key)
    assert r3.status_code == 409  # mesma chave com valor diferente


def test_concurrent_payments_two_admins(app, kiko, romario):
    """Ricardo e Romario registram ao mesmo tempo: 10 requisições simultâneas com a MESMA chave
    geram 1 pagamento; 2 pagamentos diferentes que juntos excedem o saldo -> só um passa."""
    c = _client(kiko, "Cliente Concorrência")
    k = _contract(kiko, c["id"], principal="200.00", n=2).json()
    key = "conc-" + uuid.uuid4().hex

    def pay(admin, amount, k_):
        with TestClient(app) as tc:
            return tc.post(f"/api/contracts/{k['id']}/payments", json={"amount": amount, "paid_on": str(date.today())}, headers={**admin.h, "Idempotency-Key": k_}).status_code

    with ThreadPoolExecutor(max_workers=10) as ex:
        codes = list(ex.map(lambda i: pay(kiko if i % 2 else romario, "50.00", key), range(10)))
    assert set(codes) == {201}
    det = kiko.get(f"/api/contracts/{k['id']}").json()
    assert det["paid_total"] == "50.00" and len(det["payments"]) == 1
    with ThreadPoolExecutor(max_workers=2) as ex:
        codes = list(ex.map(lambda a: pay(a, "120.00", uuid.uuid4().hex), [kiko, romario]))
    assert sorted(codes) == [201, 422]
    det = kiko.get(f"/api/contracts/{k['id']}").json()
    assert det["paid_total"] == "170.00"
    assert sum(Decimal(i["paid_amount"]) for i in det["installments"]) == Decimal("170.00")


def test_dispute_blocks_and_audits(kiko, romario):
    c = _client(kiko, "Cliente Contestação")
    k = _contract(kiko, c["id"]).json()
    r = romario.post(f"/api/contracts/{k['id']}/status", json={"status": "disputed", "reason": "Cliente contesta o valor da parcela 2", "version": k["version"]})
    assert r.status_code == 200 and r.json()["status"] == "disputed"
    cal = kiko.get("/api/calendar", params={"date_from": str(date.today() - timedelta(days=30)), "date_to": str(date.today() + timedelta(days=30))}).json()
    assert all(d["contract_id"] != k["id"] for d in cal["dues"])  # contestado não aparece como vencimento
    hist = kiko.get("/api/audit", params={"entity_type": "contract", "entity_id": k["id"]}).json()["items"]
    assert hist[0]["action"] == "status_disputed" and hist[0]["who"] == "Romario" and "contesta" in hist[0]["reason"]


def test_dashboard_real_numbers(kiko):
    d = kiko.get("/api/dashboard").json()
    for key in ("clients_total", "receivable_open", "received_period", "expected_period", "cashflow", "upcoming", "recent_activity", "pending_review"):
        assert key in d
    assert Decimal(d["receivable_open"]) > 0 and len(d["cashflow"]) == 8
    s = kiko.get("/api/search", params={"q": "Pagamentos"}).json()
    assert any(x["name"] == "Cliente Pagamentos" for x in s["clients"])
    assert "cpf" not in str(s["clients"]).lower()
