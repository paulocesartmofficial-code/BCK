import pyotp

from .conftest import NEW_PASSWORDS, PASSWORDS, Admin, login


def test_health_and_ready(client):
    assert client.get("/health").json()["status"] == "ok"
    r = client.get("/ready")
    assert r.status_code == 200 and r.json()["db"] == "ok"


def test_no_public_registration(client):
    paths = client.get("/api/openapi.json").json()["paths"]
    assert not any("register" in p or "signup" in p for p in paths)


def test_all_api_routes_require_auth(client):
    open_paths = {"/api/auth/login", "/api/auth/mfa", "/api/auth/refresh", "/api/openapi.json", "/api/docs", "/api/redoc"}
    spec = client.get("/api/openapi.json").json()["paths"]
    checked = 0
    for path, ops in spec.items():
        if path in open_paths or not path.startswith("/api/"):
            continue
        url = path
        for seg in ("{client_id}", "{contract_id}", "{payment_id}", "{doc_id}", "{event_id}", "{comm_id}", "{batch_id}", "{file_id}", "{rec_id}", "{session_id}"):
            url = url.replace(seg, "00000000-0000-0000-0000-000000000000")
        url = url.replace("{row_id}", "1").replace("{user_id}", "1").replace("{tpl_id}", "1").replace("{key}", "company")
        for method in ops:
            r = client.request(method.upper(), url)
            assert r.status_code == 401, f"{method} {path} -> {r.status_code}"
            checked += 1
    assert checked > 50


def test_first_login_requires_password_change_then_both_admins_see_same_data(client, kiko, romario):
    me_k = kiko.get("/api/auth/me").json()
    me_r = romario.get("/api/auth/me").json()
    assert me_k["username"] == "kiko" and me_k["nickname"] == "Kiko" and me_k["role"] == "ADMIN"
    assert me_r["username"] == "romario" and me_r["role"] == "ADMIN"
    assert not me_k["must_change_password"]
    assert kiko.get("/api/dashboard").json()["clients_total"] == romario.get("/api/dashboard").json()["clients_total"]


def test_initial_password_blocks_data_routes(client, app):
    # cria conta temporária pelo CLI com troca obrigatória e confere bloqueio
    import os

    from app.cli import bootstrap

    os.environ.update(BCK_ADMIN1_USERNAME="temp", BCK_ADMIN1_PASSWORD="Provisoria-Xy-1234", BCK_ADMIN1_NAME="Temp", BCK_ADMIN2_USERNAME="")
    bootstrap()
    t = login(client, "temp", "Provisoria-Xy-1234")
    r = client.get("/api/clients", headers={"Authorization": f"Bearer {t['access_token']}"})
    assert r.status_code == 403 and r.json()["detail"]["code"] == "password_change_required"
    from sqlalchemy import update

    from app.db import SessionLocal
    from app.models import User

    with SessionLocal() as db:
        db.execute(update(User).where(User.username == "temp").values(is_active=False))
        db.commit()


def test_wrong_password_and_lockout(client, romario):
    for _ in range(5):
        r = client.post("/api/auth/login", json={"username": "romario", "password": "errada"})
        assert r.status_code == 401
    r = client.post("/api/auth/login", json={"username": "romario", "password": NEW_PASSWORDS["romario"]})
    assert r.status_code == 423  # bloqueada mesmo com a senha certa
    from sqlalchemy import update

    from app.db import SessionLocal
    from app.models import User

    with SessionLocal() as db:
        db.execute(update(User).where(User.username == "romario").values(locked_until=None, failed_logins=0))
        db.commit()
    assert client.post("/api/auth/login", json={"username": "romario", "password": NEW_PASSWORDS["romario"]}).status_code == 200
    log = romario.get("/api/auth/access-log").json()
    assert any(e["reason"] == "senha_incorreta" for e in log)


def test_unknown_user_same_message(client):
    r = client.post("/api/auth/login", json={"username": "ninguem", "password": "x"})
    assert r.status_code == 401 and r.json()["detail"] == "Usuário ou senha incorretos"


def test_weak_password_rejected(kiko):
    r = kiko.post("/api/auth/change-password", json={"current_password": NEW_PASSWORDS["kiko"], "new_password": "123"})
    assert r.status_code == 422


def test_refresh_rotation_and_logout(client):
    t = login(client, "kiko", NEW_PASSWORDS["kiko"], device="celular-teste")
    r = client.post("/api/auth/refresh", json={"refresh_token": t["refresh_token"]})
    assert r.status_code == 200
    new = r.json()
    assert client.post("/api/auth/refresh", json={"refresh_token": t["refresh_token"]}).status_code == 401  # antigo não vale mais
    h = {"Authorization": f"Bearer {new['access_token']}"}
    sessions = client.get("/api/auth/sessions", headers=h).json()
    assert any(s["device_name"] == "celular-teste" and s["current"] for s in sessions)
    assert client.post("/api/auth/logout", headers=h).status_code == 200
    assert client.get("/api/auth/me", headers=h).status_code == 401  # sessão revogada vale na hora


def test_revoke_other_device(client, kiko):
    other = login(client, "kiko", NEW_PASSWORDS["kiko"], device="tablet")
    r = kiko.delete(f"/api/auth/sessions/{other['session_id']}")
    assert r.status_code == 200
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {other['access_token']}"}).status_code == 401


def test_2fa_full_flow(client):
    a = Admin(client, "romario")
    a.tokens = login(client, "romario", NEW_PASSWORDS["romario"])
    setup = a.post("/api/auth/2fa/setup").json()
    assert setup["qr_png"].startswith("data:image/png;base64,")
    totp = pyotp.TOTP(setup["secret"])
    assert a.post("/api/auth/2fa/enable", json={"code": "000000"}).status_code == 400
    r = a.post("/api/auth/2fa/enable", json={"code": totp.now()})
    codes = r.json()["recovery_codes"]
    assert len(codes) == 8
    step = client.post("/api/auth/login", json={"username": "romario", "password": NEW_PASSWORDS["romario"]}).json()
    assert step["mfa_required"] and "access_token" not in step
    assert client.post("/api/auth/mfa", json={"mfa_token": step["mfa_token"], "code": "123456"}).status_code == 401
    ok = client.post("/api/auth/mfa", json={"mfa_token": step["mfa_token"], "code": totp.now()})
    assert ok.status_code == 200 and ok.json()["user"]["totp_enabled"]
    # código de recuperação funciona uma única vez
    step = client.post("/api/auth/login", json={"username": "romario", "password": NEW_PASSWORDS["romario"]}).json()
    assert client.post("/api/auth/mfa", json={"mfa_token": step["mfa_token"], "recovery_code": codes[0].lower()}).status_code == 200
    step = client.post("/api/auth/login", json={"username": "romario", "password": NEW_PASSWORDS["romario"]}).json()
    assert client.post("/api/auth/mfa", json={"mfa_token": step["mfa_token"], "recovery_code": codes[0]}).status_code == 401
    # desativa para os outros testes
    a.tokens = ok.json()
    assert a.post("/api/auth/2fa/disable", json={"password": NEW_PASSWORDS["romario"], "code": totp.now()}).status_code == 200


def test_peer_password_reset(client, kiko, romario):
    from app.cli import bootstrap  # noqa: F401

    admins = kiko.get("/api/auth/admins").json()
    rom = next(a for a in admins if a["username"] == "romario")
    assert kiko.post(f"/api/auth/admins/{rom['id']}/reset-password", json={"my_password": "errada", "temporary_password": "Temporaria-123"}).status_code == 400
    r = kiko.post(f"/api/auth/admins/{rom['id']}/reset-password", json={"my_password": NEW_PASSWORDS["kiko"], "temporary_password": "Temporaria-123"})
    assert r.status_code == 200
    t = login(client, "romario", "Temporaria-123")
    assert t["user"]["must_change_password"]
    h = {"Authorization": f"Bearer {t['access_token']}"}
    assert client.post("/api/auth/change-password", headers=h, json={"current_password": "Temporaria-123", "new_password": NEW_PASSWORDS["romario"]}).status_code == 200
    assert romario.get("/api/auth/me").status_code == 401  # sessões antigas encerradas pelo reset
    romario.tokens = login(client, "romario", NEW_PASSWORDS["romario"])
