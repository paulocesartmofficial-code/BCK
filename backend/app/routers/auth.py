import base64
import io
import uuid
from datetime import timedelta

import jwt
import qrcode
from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..core import AuthContext, audit, client_ip, get_admin, get_auth, now_utc
from ..db import get_db
from ..models import AccessLog, DeviceSession, RecoveryCode, User
from ..ratelimit import enforce
from ..security import (
    create_access_token,
    create_purpose_token,
    decode_token,
    decrypt_field,
    dummy_verify,
    encrypt_field,
    hash_password,
    hash_refresh,
    new_recovery_codes,
    new_refresh_token,
    new_totp_secret,
    normalize_recovery_code,
    password_problems,
    totp_uri,
    verify_password,
    verify_totp,
)

router = APIRouter(prefix="/api/auth", tags=["autenticação"])


class LoginIn(BaseModel):
    username: str = Field(min_length=1, max_length=40)
    password: str = Field(min_length=1, max_length=200)
    device_name: str = Field("Navegador", max_length=120)


class MfaIn(BaseModel):
    mfa_token: str
    code: str | None = None
    recovery_code: str | None = None
    device_name: str = Field("Navegador", max_length=120)


class RefreshIn(BaseModel):
    refresh_token: str


class ChangePasswordIn(BaseModel):
    current_password: str
    new_password: str = Field(max_length=200)


class CodeIn(BaseModel):
    code: str


class DisableMfaIn(BaseModel):
    password: str
    code: str


class ResetPeerIn(BaseModel):
    my_password: str
    temporary_password: str


def user_out(u: User) -> dict:
    return {
        "id": u.id,
        "username": u.username,
        "full_name": u.full_name,
        "nickname": u.nickname,
        "email": u.email,
        "role": u.role,
        "totp_enabled": u.totp_enabled,
        "must_change_password": u.must_change_password,
        "password_changed_at": u.password_changed_at,
        "preferences": u.preferences or {},
    }


def _log(db: Session, request: Request, username: str, user: User | None, ok: bool, reason: str) -> None:
    db.add(
        AccessLog(
            username=username[:60],
            user_id=user.id if user else None,
            ip=client_ip(request),
            user_agent=(request.headers.get("user-agent") or "")[:300],
            success=ok,
            reason=reason,
        )
    )


def _issue(db: Session, request: Request, user: User, device_name: str) -> dict:
    s = get_settings()
    raw, hashed = new_refresh_token()
    sess = DeviceSession(
        user_id=user.id,
        refresh_hash=hashed,
        device_name=device_name[:120] or "Dispositivo",
        user_agent=(request.headers.get("user-agent") or "")[:300],
        ip=client_ip(request),
        expires_at=now_utc() + timedelta(days=s.refresh_token_days),
    )
    db.add(sess)
    db.flush()
    return {
        "access_token": create_access_token(user.id, str(sess.id)),
        "refresh_token": raw,
        "token_type": "bearer",
        "expires_in": s.access_token_minutes * 60,
        "session_id": str(sess.id),
        "user": user_out(user),
    }


def _register_failure(db: Session, user: User) -> None:
    s = get_settings()
    user.failed_logins += 1
    if user.failed_logins >= s.login_max_failures:
        user.locked_until = now_utc() + timedelta(minutes=s.login_lock_minutes)
        user.failed_logins = 0


def _check_locked(user: User) -> None:
    if user.locked_until and user.locked_until > now_utc():
        mins = int((user.locked_until - now_utc()).total_seconds() // 60) + 1
        raise HTTPException(
            status.HTTP_423_LOCKED,
            {"code": "locked", "message": f"Conta bloqueada por excesso de tentativas. Tente em {mins} min."},
        )


@router.post("/login")
def login(body: LoginIn, request: Request, db: Session = Depends(get_db)):
    enforce(request, "login", limit=10, window_s=60)
    username = body.username.strip().lower()
    user = db.scalar(select(User).where(User.username == username))
    if user is None or not user.is_active:
        dummy_verify()
        _log(db, request, username, None, False, "usuario_inexistente")
        db.commit()
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Usuário ou senha incorretos")
    _check_locked(user)
    if not verify_password(body.password, user.password_hash):
        _register_failure(db, user)
        _log(db, request, username, user, False, "senha_incorreta")
        db.commit()
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Usuário ou senha incorretos")
    if user.totp_enabled:
        _log(db, request, username, user, True, "senha_ok_aguardando_2fa")
        db.commit()
        return {"mfa_required": True, "mfa_token": create_purpose_token(user.id, "mfa", minutes=5)}
    user.failed_logins = 0
    out = _issue(db, request, user, body.device_name)
    _log(db, request, username, user, True, "login")
    db.commit()
    return out


@router.post("/mfa")
def mfa(body: MfaIn, request: Request, db: Session = Depends(get_db)):
    enforce(request, "mfa", limit=10, window_s=60)
    try:
        payload = decode_token(body.mfa_token, "mfa")
    except jwt.InvalidTokenError:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Etapa de verificação expirou. Faça login novamente.")
    user = db.get(User, int(payload["sub"]))
    if user is None or not user.totp_enabled:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Verificação inválida")
    _check_locked(user)
    ok, reason = False, "codigo_2fa_incorreto"
    if body.code:
        ok = verify_totp(decrypt_field(user.totp_secret_enc or ""), body.code)
        reason = "login_2fa" if ok else reason
    elif body.recovery_code:
        code = normalize_recovery_code(body.recovery_code)
        for rc in db.scalars(select(RecoveryCode).where(RecoveryCode.user_id == user.id, RecoveryCode.used_at.is_(None))):
            if verify_password(code, rc.code_hash):
                rc.used_at = now_utc()
                ok, reason = True, "login_codigo_recuperacao"
                break
    if not ok:
        _register_failure(db, user)
        _log(db, request, user.username, user, False, reason)
        db.commit()
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Código incorreto")
    user.failed_logins = 0
    out = _issue(db, request, user, body.device_name)
    _log(db, request, user.username, user, True, reason)
    db.commit()
    return out


@router.post("/refresh")
def refresh(body: RefreshIn, request: Request, db: Session = Depends(get_db)):
    enforce(request, "refresh", limit=60, window_s=60)
    sess = db.scalar(select(DeviceSession).where(DeviceSession.refresh_hash == hash_refresh(body.refresh_token)))
    if sess is None or sess.revoked_at is not None or sess.expires_at < now_utc():
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, {"code": "session_revoked", "message": "Sessão encerrada"})
    user = db.get(User, sess.user_id)
    if user is None or not user.is_active:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Usuário inativo")
    # rotação: o refresh antigo deixa de valer
    raw, hashed = new_refresh_token()
    sess.refresh_hash = hashed
    sess.last_used_at = now_utc()
    sess.ip = client_ip(request)
    db.commit()
    return {
        "access_token": create_access_token(user.id, str(sess.id)),
        "refresh_token": raw,
        "token_type": "bearer",
        "expires_in": get_settings().access_token_minutes * 60,
        "session_id": str(sess.id),
        "user": user_out(user),
    }


@router.post("/logout")
def logout(ctx: AuthContext = Depends(get_auth), db: Session = Depends(get_db)):
    sess = db.get(DeviceSession, ctx.session.id)
    sess.revoked_at = now_utc()
    db.commit()
    return {"ok": True}


@router.get("/me")
def me(ctx: AuthContext = Depends(get_auth)):
    return user_out(ctx.user)


@router.patch("/me/preferences")
def set_prefs(prefs: dict, ctx: AuthContext = Depends(get_auth), db: Session = Depends(get_db)):
    allowed = {"theme", "hide_values", "notify_due_days", "notify_hour", "notifications_enabled"}
    user = db.get(User, ctx.user.id)
    merged = dict(user.preferences or {})
    for k, v in prefs.items():
        if k in allowed:
            merged[k] = v
    user.preferences = merged
    db.commit()
    return merged


@router.post("/change-password")
def change_password(body: ChangePasswordIn, request: Request, ctx: AuthContext = Depends(get_auth), db: Session = Depends(get_db)):
    enforce(request, "chpw", limit=10, window_s=300)
    user = db.get(User, ctx.user.id)
    if not verify_password(body.current_password, user.password_hash):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Senha atual incorreta")
    problems = password_problems(body.new_password, user.username)
    if verify_password(body.new_password, user.password_hash):
        problems.append("a nova senha deve ser diferente da atual")
    if problems:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, {"code": "weak_password", "message": "Senha fraca: " + "; ".join(problems)})
    user.password_hash = hash_password(body.new_password)
    user.must_change_password = False
    user.password_changed_at = now_utc()
    # encerra as outras sessões deste usuário
    for s in db.scalars(select(DeviceSession).where(DeviceSession.user_id == user.id, DeviceSession.revoked_at.is_(None))):
        if s.id != ctx.session.id:
            s.revoked_at = now_utc()
    audit(db, user, "password_changed", "user", user.id, request=request, sync=False)
    db.commit()
    return {"ok": True}


@router.post("/2fa/setup")
def mfa_setup(ctx: AuthContext = Depends(get_auth), db: Session = Depends(get_db)):
    user = db.get(User, ctx.user.id)
    if user.totp_enabled:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "2FA já está ativo")
    secret = new_totp_secret()
    user.totp_secret_enc = encrypt_field(secret)
    db.commit()
    uri = totp_uri(secret, user.username)
    img = qrcode.make(uri)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return {
        "secret": secret,
        "otpauth_uri": uri,
        "qr_png": "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode(),
    }


@router.post("/2fa/enable")
def mfa_enable(body: CodeIn, request: Request, ctx: AuthContext = Depends(get_auth), db: Session = Depends(get_db)):
    user = db.get(User, ctx.user.id)
    if not user.totp_secret_enc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Inicie a configuração do 2FA primeiro")
    if not verify_totp(decrypt_field(user.totp_secret_enc), body.code):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Código incorreto. Confira o horário do celular.")
    user.totp_enabled = True
    for rc in db.scalars(select(RecoveryCode).where(RecoveryCode.user_id == user.id)):
        rc.used_at = rc.used_at or now_utc()
    codes = new_recovery_codes()
    for c in codes:
        db.add(RecoveryCode(user_id=user.id, code_hash=hash_password(normalize_recovery_code(c))))
    audit(db, user, "2fa_enabled", "user", user.id, request=request, sync=False)
    db.commit()
    return {"ok": True, "recovery_codes": codes}


@router.post("/2fa/disable")
def mfa_disable(body: DisableMfaIn, request: Request, ctx: AuthContext = Depends(get_auth), db: Session = Depends(get_db)):
    user = db.get(User, ctx.user.id)
    if not user.totp_enabled:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "2FA não está ativo")
    if not verify_password(body.password, user.password_hash) or not verify_totp(decrypt_field(user.totp_secret_enc), body.code):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Senha ou código incorretos")
    user.totp_enabled = False
    user.totp_secret_enc = None
    audit(db, user, "2fa_disabled", "user", user.id, request=request, sync=False)
    db.commit()
    return {"ok": True}


@router.get("/sessions")
def sessions(ctx: AuthContext = Depends(get_auth), db: Session = Depends(get_db)):
    rows = db.scalars(
        select(DeviceSession)
        .where(DeviceSession.user_id == ctx.user.id, DeviceSession.revoked_at.is_(None), DeviceSession.expires_at > now_utc())
        .order_by(DeviceSession.last_used_at.desc())
    )
    return [
        {
            "id": str(s.id),
            "device_name": s.device_name,
            "user_agent": s.user_agent,
            "ip": s.ip,
            "created_at": s.created_at,
            "last_used_at": s.last_used_at,
            "current": s.id == ctx.session.id,
        }
        for s in rows
    ]


@router.delete("/sessions/{session_id}")
def revoke_session(session_id: uuid.UUID, ctx: AuthContext = Depends(get_auth), db: Session = Depends(get_db)):
    s = db.get(DeviceSession, session_id)
    if s is None or s.user_id != ctx.user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Sessão não encontrada")
    s.revoked_at = now_utc()
    db.commit()
    return {"ok": True}


@router.get("/access-log")
def access_log(limit: int = 50, ctx: AuthContext = Depends(get_admin), db: Session = Depends(get_db)):
    rows = db.scalars(select(AccessLog).order_by(AccessLog.id.desc()).limit(min(limit, 200)))
    return [
        {"username": r.username, "ip": r.ip, "user_agent": r.user_agent, "success": r.success, "reason": r.reason, "created_at": r.created_at}
        for r in rows
    ]


@router.get("/admins")
def admins(ctx: AuthContext = Depends(get_admin), db: Session = Depends(get_db)):
    return [
        {"id": u.id, "username": u.username, "full_name": u.full_name, "nickname": u.nickname, "totp_enabled": u.totp_enabled, "is_active": u.is_active}
        for u in db.scalars(select(User).order_by(User.id))
    ]


@router.post("/admins/{user_id}/reset-password")
def reset_peer_password(user_id: int, body: ResetPeerIn, request: Request, ctx: AuthContext = Depends(get_admin), db: Session = Depends(get_db)):
    """Recuperação de acesso: um administrador redefine a senha do outro (exige a própria senha).
    O outro será obrigado a trocar a senha no próximo login, e todas as sessões dele são encerradas."""
    enforce(request, "resetpeer", limit=5, window_s=600)
    me_ = db.get(User, ctx.user.id)
    if not verify_password(body.my_password, me_.password_hash):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Sua senha está incorreta")
    if user_id == me_.id:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Use 'alterar senha' para a sua própria conta")
    peer = db.get(User, user_id)
    if peer is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Administrador não encontrado")
    problems = password_problems(body.temporary_password, peer.username)
    if problems:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, {"code": "weak_password", "message": "Senha fraca: " + "; ".join(problems)})
    peer.password_hash = hash_password(body.temporary_password)
    peer.must_change_password = True
    peer.locked_until = None
    peer.failed_logins = 0
    for s in db.scalars(select(DeviceSession).where(DeviceSession.user_id == peer.id, DeviceSession.revoked_at.is_(None))):
        s.revoked_at = now_utc()
    audit(db, me_, "peer_password_reset", "user", peer.id, request=request, sync=False)
    db.commit()
    return {"ok": True}
