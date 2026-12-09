"""Comandos administrativos executados no servidor (via SSH), ex.:

  docker compose exec bck-api python -m app.cli bootstrap
  docker compose exec bck-api python -m app.cli reset-password kiko
  docker compose exec bck-api python -m app.cli unlock romario
  docker compose exec bck-api python -m app.cli disable-2fa kiko

As senhas iniciais vêm de variáveis de ambiente (BCK_ADMIN1_PASSWORD...) definidas na instalação
ou são digitadas no terminal. Elas NUNCA ficam no código. No primeiro login a troca é obrigatória.
"""
import argparse
import getpass
import os
import sys

from sqlalchemy import select

from .core import audit
from .db import SessionLocal
from .models import DeviceSession, User
from .security import hash_password, password_problems


def _ask_password(username: str, env_name: str | None = None) -> str:
    pw = os.environ.get(env_name, "") if env_name else ""
    if pw:
        return pw
    if not sys.stdin.isatty():
        raise SystemExit(f"Defina {env_name} ou rode o comando em um terminal interativo.")
    while True:
        p1 = getpass.getpass(f"Senha inicial para '{username}': ")
        problems = password_problems(p1, username)
        if problems:
            print("Senha fraca: " + "; ".join(problems))
            continue
        if getpass.getpass("Repita a senha: ") != p1:
            print("As senhas não conferem.")
            continue
        return p1


def bootstrap() -> None:
    created = 0
    with SessionLocal() as db:
        for n in (1, 2):
            username = os.environ.get(f"BCK_ADMIN{n}_USERNAME", "").strip().lower()
            if not username:
                continue
            if db.scalar(select(User).where(User.username == username)):
                print(f"- '{username}' já existe (mantido sem alterações)")
                continue
            pw = _ask_password(username, f"BCK_ADMIN{n}_PASSWORD")
            problems = password_problems(pw, username)
            if problems:
                raise SystemExit(f"Senha de '{username}' fraca: " + "; ".join(problems))
            u = User(
                username=username,
                full_name=os.environ.get(f"BCK_ADMIN{n}_NAME", username).strip(),
                nickname=(os.environ.get(f"BCK_ADMIN{n}_NICKNAME") or None),
                role="ADMIN",
                password_hash=hash_password(pw),
                must_change_password=True,
            )
            db.add(u)
            db.flush()
            audit(db, None, "bootstrap_admin", "user", u.id, after={"username": username}, sync=False)
            created += 1
            print(f"+ administrador '{username}' criado (troca de senha obrigatória no primeiro acesso)")
        db.commit()
    if created == 0:
        print("Nenhum administrador novo criado.")


def reset_password(username: str) -> None:
    with SessionLocal() as db:
        u = db.scalar(select(User).where(User.username == username.lower()))
        if not u:
            raise SystemExit("Usuário não encontrado")
        pw = _ask_password(username)
        u.password_hash = hash_password(pw)
        u.must_change_password = True
        u.failed_logins, u.locked_until = 0, None
        for s in db.scalars(select(DeviceSession).where(DeviceSession.user_id == u.id, DeviceSession.revoked_at.is_(None))):
            from .core import now_utc

            s.revoked_at = now_utc()
        audit(db, None, "cli_password_reset", "user", u.id, sync=False)
        db.commit()
        print("Senha redefinida. Todas as sessões foram encerradas; troca obrigatória no próximo login.")


def unlock(username: str) -> None:
    with SessionLocal() as db:
        u = db.scalar(select(User).where(User.username == username.lower()))
        if not u:
            raise SystemExit("Usuário não encontrado")
        u.failed_logins, u.locked_until = 0, None
        audit(db, None, "cli_unlock", "user", u.id, sync=False)
        db.commit()
        print("Conta desbloqueada.")


def disable_2fa(username: str) -> None:
    with SessionLocal() as db:
        u = db.scalar(select(User).where(User.username == username.lower()))
        if not u:
            raise SystemExit("Usuário não encontrado")
        u.totp_enabled, u.totp_secret_enc = False, None
        audit(db, None, "cli_disable_2fa", "user", u.id, sync=False)
        db.commit()
        print("2FA desativado. Peça ao administrador para reativar em Configurações > Segurança.")


def main() -> None:
    p = argparse.ArgumentParser(prog="python -m app.cli")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("bootstrap")
    for c in ("reset-password", "unlock", "disable-2fa"):
        sub.add_parser(c).add_argument("username")
    a = p.parse_args()
    if a.cmd == "bootstrap":
        bootstrap()
    elif a.cmd == "reset-password":
        reset_password(a.username)
    elif a.cmd == "unlock":
        unlock(a.username)
    elif a.cmd == "disable-2fa":
        disable_2fa(a.username)


if __name__ == "__main__":
    main()
