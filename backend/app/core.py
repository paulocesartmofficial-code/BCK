"""Utilidades compartilhadas: auditoria, eventos de sincronização, normalização, dependências de auth."""
import re
import unicodedata
import uuid
from datetime import UTC, date, datetime
from decimal import Decimal

import jwt
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import inspect, select
from sqlalchemy.orm import Session

from .db import get_db
from .models import AuditLog, ChangeEvent, DeviceSession, User
from .security import decode_token


def now_utc() -> datetime:
    return datetime.now(UTC)


def strip_accents(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", s) if unicodedata.category(c) != "Mn")


def normalize_name(s: str) -> str:
    return re.sub(r"\s+", " ", strip_accents(s or "").lower()).strip()


def only_digits(s: str | None) -> str:
    return re.sub(r"\D", "", s or "")


def valid_cpf(cpf: str) -> bool:
    cpf = only_digits(cpf)
    if len(cpf) != 11 or cpf == cpf[0] * 11:
        return False
    for i in (9, 10):
        total = sum(int(cpf[j]) * ((i + 1) - j) for j in range(i))
        dv = (total * 10) % 11 % 10
        if dv != int(cpf[i]):
            return False
    return True


def mask_cpf(cpf: str | None) -> str | None:
    if not cpf:
        return None
    return f"***.{cpf[3:6]}.***-{cpf[9:]}" if len(cpf) == 11 else "***"


def jsonable(value):
    if isinstance(value, (uuid.UUID,)):
        return str(value)
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, dict):
        return {k: jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [jsonable(v) for v in value]
    return value


def snapshot(obj, exclude: set[str] | None = None) -> dict:
    exclude = (exclude or set()) | {"password_hash", "totp_secret_enc", "refresh_hash"}
    return {
        c.key: jsonable(getattr(obj, c.key))
        for c in inspect(obj).mapper.column_attrs
        if c.key not in exclude
    }


def client_ip(request: Request | None) -> str | None:
    if request is None:
        return None
    # Atrás do Caddy: confiamos apenas no X-Forwarded-For posto pelo proxy (primeiro item).
    fwd = request.headers.get("x-forwarded-for")
    if fwd:
        return fwd.split(",")[0].strip()[:64]
    return request.client.host if request.client else None


def audit(
    db: Session,
    user: User | None,
    action: str,
    entity_type: str,
    entity_id=None,
    before: dict | None = None,
    after: dict | None = None,
    reason: str | None = None,
    request: Request | None = None,
    sync: bool = True,
) -> None:
    db.add(
        AuditLog(
            user_id=user.id if user else None,
            action=action,
            entity_type=entity_type,
            entity_id=str(entity_id) if entity_id is not None else None,
            before=before,
            after=after,
            reason=reason,
            ip=client_ip(request),
        )
    )
    if sync:
        emit(db, entity_type, entity_id, action, user)


def emit(db: Session, entity_type: str, entity_id, action: str, user: User | None) -> None:
    db.add(
        ChangeEvent(
            entity_type=entity_type,
            entity_id=str(entity_id) if entity_id is not None else None,
            action=action,
            user_id=user.id if user else None,
        )
    )


def check_version(obj, expected: int | None) -> None:
    """Controle de concorrência otimista: o cliente manda a versão que editou."""
    if expected is None:
        raise HTTPException(status.HTTP_428_PRECONDITION_REQUIRED, "Envie o campo 'version' do registro editado.")
    if obj.version != expected:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            {
                "code": "conflict",
                "message": "Este registro foi alterado por outro administrador enquanto você editava. "
                "Recarregue para ver a versão atual.",
                "current_version": obj.version,
            },
        )
    obj.version += 1


# ---------------------------------------------------------------- autenticação
bearer = HTTPBearer(auto_error=False)


class AuthContext:
    def __init__(self, user: User, session: DeviceSession):
        self.user = user
        self.session = session


def get_auth(
    request: Request,
    creds: HTTPAuthorizationCredentials | None = Depends(bearer),
    db: Session = Depends(get_db),
) -> AuthContext:
    token = creds.credentials if creds else None
    if not token:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Não autenticado", headers={"WWW-Authenticate": "Bearer"})
    try:
        payload = decode_token(token, "access")
    except jwt.ExpiredSignatureError:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, {"code": "token_expired", "message": "Sessão expirada"})
    except jwt.InvalidTokenError:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Token inválido")
    session = db.get(DeviceSession, uuid.UUID(payload["sid"]))
    if session is None or session.revoked_at is not None or session.expires_at < now_utc():
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, {"code": "session_revoked", "message": "Sessão encerrada"})
    user = db.get(User, int(payload["sub"]))
    if user is None or not user.is_active:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Usuário inativo")
    request.state.user = user
    return AuthContext(user, session)


def get_admin(ctx: AuthContext = Depends(get_auth)) -> AuthContext:
    """Toda rota de dados exige ADMIN e senha já trocada após o primeiro acesso."""
    if ctx.user.role != "ADMIN":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Acesso restrito a administradores")
    if ctx.user.must_change_password:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            {"code": "password_change_required", "message": "Troque a senha inicial antes de continuar."},
        )
    return ctx


def get_one(db: Session, model, id_, label: str = "Registro"):
    try:
        key = uuid.UUID(str(id_)) if model.__table__.c.id.type.python_type is uuid.UUID else id_
    except (ValueError, NotImplementedError):
        key = id_
    obj = db.get(model, key)
    if obj is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"{label} não encontrado")
    return obj


def users_by_id(db: Session) -> dict[int, str]:
    return {u.id: (u.nickname or u.full_name) for u in db.scalars(select(User))}
