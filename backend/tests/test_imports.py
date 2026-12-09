from decimal import Decimal

import pytest

from . import fixtures_legacy as fx


def _run_worker_once():
    from app.db import SessionLocal
    from app.worker import process_imports

    with SessionLocal() as db:
        while process_imports(db):
            pass


def _upload(admin, files, label):
    r = admin.post("/api/imports", files=[("files", f) for f in files], data={"label": label})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _rows(admin, bid):
    return admin.get(f"/api/imports/{bid}", params={"page_size": 500}).json()


def test_tabular_formats_mapping_and_flags(kiko, tmp_path):
    files = [
        ("legado.csv", fx.csv_bytes(), "text/csv"),
        ("legado.xlsx", fx.xlsx_bytes(), "application/octet-stream"),
        ("legado.xlsm", fx.xlsx_bytes(macro=True), "application/octet-stream"),
        ("legado.xls", fx.xls_bytes(), "application/vnd.ms-excel"),
        ("legado.docx", fx.docx_bytes(), "application/octet-stream"),
        ("legado.pdf", fx.pdf_text_bytes(), "application/pdf"),
        ("legado.json", fx.json_bytes(), "application/json"),
    ]
    doc = fx.doc_bytes(tmp_path)
    if doc:
        files.append(("legado.doc", doc, "application/msword"))
    bid = _upload(kiko, files, "Teste formatos tabulares")
    _run_worker_once()
    b = _rows(kiko, bid)
    assert b["status"] == "review", b
    by_kind = {f["kind"]: f for f in b["files"]}
    assert by_kind["xlsm"]["status"] == "extracted"  # macro ignorada, dados lidos
    for f in b["files"]:
        assert f["status"] == "extracted", (f["name"], f["error"])
    rows = b["rows"]
    for kind in ("csv", "xlsx", "xlsm", "xls", "docx", "pdf") + (("doc",) if doc else ()):
        src = [r for r in rows if r["source_ref"].startswith(f"legado.{kind}")]
        carlos = [r for r in src if r["mapped"]["name"] == "Carlos Eduardo Teste"]
        assert carlos, f"{kind}: Carlos não encontrado em {[r['mapped'] for r in src]}"
        m = carlos[0]["mapped"]
        assert m["original_amount"] == "1500.00" and m["paid_amount"] == "500.00", (kind, m)
        assert m["document"] == "52998224725" and m["date"] == "2025-01-05" and m["due_date"] == "2025-02-05", (kind, m)
        sem_nome = [r for r in src if r["mapped"]["name"] is None]
        assert sem_nome and sem_nome[0]["status"] == "incomplete"
        ilegivel = [r for r in src if r["mapped"]["name"] == "Diego Valor Ilegível"][0]
        assert ilegivel["status"] == "incomplete" and ilegivel["mapped"]["original_amount"] is None
        assert ilegivel["mapped"]["original_amount_raw"] == "mil reais", (kind, ilegivel)  # preservado como encontrado
        assert any("repetida" in i for r in src for i in r["issues"])
    gabriel = [r for r in rows if r["mapped"]["name"] == "Gabriel App Antigo"]
    assert gabriel


@pytest.mark.parametrize("name,maker", [("comprovante.png", fx.png_bytes), ("foto.jpg", fx.jpg_bytes), ("digitalizado.pdf", fx.pdf_scanned_bytes)])
def test_ocr_sources(kiko, name, maker):
    bid = _upload(kiko, [(name, maker(), "application/octet-stream")], f"OCR {name}")
    _run_worker_once()
    b = _rows(kiko, bid)
    f = b["files"][0]
    assert f["status"] == "extracted" and "ocr" in f["method"], f
    assert "Fernanda" in (f["text_excerpt"] or "")
    assert b["rows"], b
    m = b["rows"][0]["mapped"]
    assert m["document"] == "52998224725"
    assert m["original_amount"] == "750.00" and m["paid_amount"] == "250.00", m
    assert any("OCR" in i for i in b["rows"][0]["issues"])


def test_review_commit_legacy_and_revert(kiko, romario):
    bid = _upload(kiko, [("lote.csv", fx.csv_bytes(), "text/csv")], "Lote para confirmar")
    _run_worker_once()
    b = _rows(kiko, bid)
    ok_rows = [r for r in b["rows"] if r["status"] == "ok"]
    assert len(ok_rows) >= 1
    # corrige manualmente a linha ilegível e aprova
    bad = next(r for r in b["rows"] if r["mapped"]["name"] == "Diego Valor Ilegível")
    fixed = {**bad["mapped"], "original_amount": "1000,00", "date": "13/01/2025"}
    r = romario.patch(f"/api/imports/{bid}/rows/{bad['id']}", json={"mapped": fixed, "status": "approved"})
    assert r.status_code == 200 and r.json()["mapped"]["original_amount"] == "1000.00"
    incomplete = next(r for r in b["rows"] if r["mapped"]["name"] is None)
    assert kiko.patch(f"/api/imports/{bid}/rows/{incomplete['id']}", json={"status": "approved"}).status_code == 400
    assert kiko.post(f"/api/imports/{bid}/approve-ok").json()["approved"] >= 1
    rep = kiko.post(f"/api/imports/{bid}/commit", json={"confirm": True}).json()
    assert rep["legacy_records"] >= 2 and rep["clients_created"] >= 1
    legacy = kiko.get("/api/legacy").json()["items"]
    mine = [x for x in legacy if x["import_batch_id"] == bid]
    assert mine and all(x["review_status"] == "pending" for x in mine)
    assert any(x["amount_raw"] == "R$ 1.500,00" and x["original_amount"] == "1500.00" for x in mine)
    # importado não vira contrato nem aparece como recebível
    from app.db import SessionLocal
    from app.models import Client, Contract

    with SessionLocal() as db:
        created = db.query(Client).filter(Client.import_batch_id == bid).all()
        assert created and all(c.whatsapp is None for c in created)  # sem consentimento => sem WhatsApp
        assert db.query(Contract).filter(Contract.client_id.in_([c.id for c in created])).count() == 0
    # revisão jurídica
    rec = mine[0]
    r = kiko.post(f"/api/legacy/{rec['id']}/review", json={"review_status": "legal_review", "notes": "Encaminhado ao advogado"})
    assert r.status_code == 200 and r.json()["reviewed_by"] == "Kiko"
    # desfazer o lote
    rv = kiko.post(f"/api/imports/{bid}/revert", json={"reason": "Lote de teste"}).json()
    assert rv["legacy_archived"] >= 2
    assert all(x["import_batch_id"] != bid for x in kiko.get("/api/legacy").json()["items"])
    with SessionLocal() as db:
        assert all(c.archived_at is not None for c in db.query(Client).filter(Client.import_batch_id == bid))
    hist = kiko.get("/api/audit", params={"entity_type": "import", "entity_id": bid}).json()["items"]
    assert {"create", "commit", "revert"} <= {h["action"] for h in hist}
    # original preservado e baixável, com o mesmo hash
    f = _rows(kiko, bid)["files"][0]
    dl = kiko.get(f"/api/imports/files/{f['id']}/original")
    import hashlib

    assert hashlib.sha256(dl.content).hexdigest() == f["sha256"]


def test_rejects_unknown_types(kiko):
    r = kiko.post("/api/imports", files=[("files", ("virus.exe", b"MZ\x90\x00" + b"\0" * 50, "application/octet-stream"))])
    assert r.status_code == 415
