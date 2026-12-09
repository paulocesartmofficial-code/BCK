from .conftest import valid_cpf_gen


def _new(admin, name, cpf=None, phone=None, **kw):
    return admin.post("/api/clients", json={"full_name": name, "cpf": cpf, "phone": phone, **kw})


def test_create_search_and_masking(kiko, romario):
    cpf = valid_cpf_gen(123456789)
    r = _new(kiko, "Maria  Aparecida da Silva", cpf, "(35) 99999-0001", email="maria@example.com", whatsapp_consent=True, consent_source="Autorizou por escrito no contrato")
    assert r.status_code == 201, r.text
    c = r.json()
    assert c["full_name"] == "Maria Aparecida da Silva" and c["cpf"] == cpf and c["created_by"] == "Kiko"
    lst = romario.get("/api/clients", params={"q": "aparecida"}).json()
    assert lst["total"] >= 1
    item = next(i for i in lst["items"] if i["id"] == c["id"])
    assert item["cpf"].startswith("***") and item["cpf"] != cpf  # mascarado na listagem
    assert romario.get("/api/clients", params={"q": "99999-0001"}).json()["total"] >= 1


def test_invalid_cpf_rejected(kiko):
    r = _new(kiko, "Fulano de Tal", "111.111.111-11")
    assert r.status_code == 422 and "CPF" in r.json()["detail"]["message"]


def test_duplicate_detection(kiko, romario):
    cpf = valid_cpf_gen(222333444)
    assert _new(kiko, "José Pereira", cpf, "35988887777").status_code == 201
    r = _new(romario, "José Pereira Filho", cpf)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "duplicate_cpf"
    r = _new(romario, "Jose  Pereira", None, None)  # mesmo nome sem acento
    assert r.status_code == 409 and r.json()["detail"]["code"] == "possible_duplicate"
    r = _new(romario, "Jose Pereira", None, None, confirm_duplicate=True)
    assert r.status_code == 201


def test_concurrent_edit_conflict(kiko, romario):
    c = _new(kiko, "Ana Concorrência Teste", None, "35911112222").json()
    body = {"full_name": "Ana Concorrência Teste", "phone": "35911112222", "version": c["version"]}
    r1 = kiko.put(f"/api/clients/{c['id']}", json={**body, "notes": "edição do Kiko"})
    assert r1.status_code == 200
    r2 = romario.put(f"/api/clients/{c['id']}", json={**body, "notes": "edição do Romario"})
    assert r2.status_code == 409 and r2.json()["detail"]["code"] == "conflict"
    det = romario.get(f"/api/clients/{c['id']}").json()["client"]
    assert det["notes"] == "edição do Kiko" and det["updated_by"] == "Kiko"


def test_archive_and_lgpd_export(kiko):
    c = _new(kiko, "Cliente Arquivável", None, "35933334444").json()
    assert kiko.post(f"/api/clients/{c['id']}/archive", json={"reason": "pedido do titular"}).status_code == 200
    assert all(i["id"] != c["id"] for i in kiko.get("/api/clients").json()["items"])
    assert any(i["id"] == c["id"] for i in kiko.get("/api/clients", params={"archived": True}).json()["items"])
    data = kiko.get(f"/api/clients/{c['id']}/export").json()
    assert data["client"]["full_name"] == "Cliente Arquivável"
    audit = kiko.get("/api/audit", params={"entity_type": "client", "entity_id": c["id"]}).json()["items"]
    assert {a["action"] for a in audit} >= {"create", "archive", "lgpd_export"}


def test_document_upload_validation(kiko):
    c = _new(kiko, "Cliente Com Documento", None, "35955556666").json()
    pdf = b"%PDF-1.4\n%fake minimal\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF"
    r = kiko.post(f"/api/clients/{c['id']}/documents", files={"file": ("rg.pdf", pdf, "application/pdf")}, data={"kind": "documento", "description": "RG"})
    assert r.status_code == 201, r.text
    doc = r.json()
    dl = kiko.get(f"/api/documents/{doc['id']}/download")
    assert dl.status_code == 200 and dl.content == pdf and "attachment" in dl.headers["content-disposition"]
    exe = b"MZ\x90\x00" + b"\x00" * 100
    r = kiko.post(f"/api/clients/{c['id']}/documents", files={"file": ("comprovante.pdf", exe, "application/pdf")})
    assert r.status_code == 415  # executável disfarçado de PDF é recusado
    r = kiko.post(f"/api/clients/{c['id']}/documents", files={"file": ("x.html", b"<script>alert(1)</script>", "text/html")})
    assert r.status_code == 415


def test_upload_size_limit(kiko, monkeypatch):
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "max_upload_mb", 1)
    c = _new(kiko, "Cliente Arquivo Grande", None, "35977778888").json()
    big = b"%PDF-1.4\n" + b"0" * (1024 * 1024 + 10)
    r = kiko.post(f"/api/clients/{c['id']}/documents", files={"file": ("grande.pdf", big, "application/pdf")})
    assert r.status_code == 413
