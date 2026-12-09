"""Testes contra um PostgreSQL REAL (não SQLite), com dados fictícios.

Variáveis: TEST_DATABASE_URL (padrão: postgresql+psycopg://bck:bck_test_only@localhost/bck_test).
O banco de teste é recriado do zero a cada execução com as migrações do Alembic.
"""
import os
import secrets
import tempfile
import uuid

import pytest

TEST_DB = os.environ.get("TEST_DATABASE_URL", "postgresql+psycopg://bck:bck_test_only@localhost/bck_test")
os.environ["DATABASE_URL"] = TEST_DB
os.environ["JWT_SECRET"] = secrets.token_hex(32)
os.environ["BCK_ENV"] = "test"
os.environ["BCK_DATA_DIR"] = tempfile.mkdtemp(prefix="bck-test-data-")
os.environ["BCK_BACKUP_DIR"] = tempfile.mkdtemp(prefix="bck-test-backups-")

from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine, text  # noqa: E402

PASSWORDS = {"kiko": "Ricardo-Teste-2026", "romario": "Rgm-Teste-2026x"}
NEW_PASSWORDS = {"kiko": "Nova-Senha-Rk-99", "romario": "Nova-Senha-Rg-99"}


def _reset_db():
    url = TEST_DB.replace("+psycopg", "")
    base, dbname = url.rsplit("/", 1)
    eng = create_engine(TEST_DB.rsplit("/", 1)[0] + "/postgres", isolation_level="AUTOCOMMIT")
    with eng.connect() as c:
        c.execute(text(f"SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = '{dbname}' AND pid <> pg_backend_pid()"))
        c.execute(text(f'DROP DATABASE IF EXISTS "{dbname}"'))
        c.execute(text(f'CREATE DATABASE "{dbname}"'))
    eng.dispose()
    cfg = Config(os.path.join(os.path.dirname(__file__), "..", "alembic.ini"))
    cfg.set_main_option("script_location", os.path.join(os.path.dirname(__file__), "..", "alembic"))
    command.upgrade(cfg, "head")


@pytest.fixture(scope="session")
def app():
    _reset_db()
    os.environ.update(
        BCK_ADMIN1_USERNAME="kiko", BCK_ADMIN1_NAME="Ricardo", BCK_ADMIN1_NICKNAME="Kiko", BCK_ADMIN1_PASSWORD=PASSWORDS["kiko"],
        BCK_ADMIN2_USERNAME="romario", BCK_ADMIN2_NAME="Romario", BCK_ADMIN2_PASSWORD=PASSWORDS["romario"],
    )
    from app.cli import bootstrap

    bootstrap()
    from app.main import app as fastapi_app

    return fastapi_app


@pytest.fixture(scope="session")
def client(app):
    with TestClient(app) as c:
        yield c


@pytest.fixture(autouse=True)
def _no_rate_limit():
    from app.ratelimit import limiter

    limiter.reset()
    yield


def login(client, username, password, device="pytest"):
    r = client.post("/api/auth/login", json={"username": username, "password": password, "device_name": device})
    assert r.status_code == 200, r.text
    return r.json()


class Admin:
    def __init__(self, client, username):
        self.client = client
        self.username = username
        self.tokens = None

    @property
    def h(self):
        return {"Authorization": f"Bearer {self.tokens['access_token']}"}

    def get(self, url, **kw):
        return self.client.get(url, headers={**self.h, **kw.pop("headers", {})}, **kw)

    def post(self, url, **kw):
        return self.client.post(url, headers={**self.h, **kw.pop("headers", {})}, **kw)

    def put(self, url, **kw):
        return self.client.put(url, headers={**self.h, **kw.pop("headers", {})}, **kw)

    def patch(self, url, **kw):
        return self.client.patch(url, headers={**self.h, **kw.pop("headers", {})}, **kw)

    def delete(self, url, **kw):
        return self.client.delete(url, headers={**self.h, **kw.pop("headers", {})}, **kw)


def _ready_admin(client, username) -> Admin:
    a = Admin(client, username)
    r = client.post("/api/auth/login", json={"username": username, "password": NEW_PASSWORDS[username]})
    if r.status_code == 200 and "access_token" in r.json():
        a.tokens = r.json()
        return a
    a.tokens = login(client, username, PASSWORDS[username])
    r = a.post("/api/auth/change-password", json={"current_password": PASSWORDS[username], "new_password": NEW_PASSWORDS[username]})
    assert r.status_code == 200, r.text
    a.tokens = login(client, username, NEW_PASSWORDS[username])
    return a


@pytest.fixture(scope="session")
def kiko(client) -> Admin:
    return _ready_admin(client, "kiko")


@pytest.fixture(scope="session")
def romario(client) -> Admin:
    return _ready_admin(client, "romario")


def idem() -> dict:
    return {"Idempotency-Key": uuid.uuid4().hex}


def valid_cpf_gen(seed: int) -> str:
    base = f"{seed:09d}"[-9:]
    digits = [int(c) for c in base]
    for i in (9, 10):
        s = sum(d * ((i + 1) - j) for j, d in enumerate(digits[:i]))
        digits.append((s * 10) % 11 % 10)
    return "".join(map(str, digits))
