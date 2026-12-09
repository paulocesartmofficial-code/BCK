"""Senhas (Argon2id), tokens (JWT curto + refresh opaco), 2FA (TOTP) e criptografia de campos."""
import base64
import hashlib
import hmac
import secrets
from datetime import UTC, datetime, timedelta

import jwt
import pyotp
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from .config import get_settings

# Parâmetros OWASP para Argon2id (m=19 MiB, t=2, p=1) — leve o bastante para VPS de 2 GB.
_ph = PasswordHasher(time_cost=2, memory_cost=19456, parallelism=1)

PASSWORD_MIN_LEN = 10


def hash_password(password: str) -> str:
    return _ph.hash(password)


def verify_password(password: str, hashed: str) -> bool:
    try:
        return _ph.verify(hashed, password)
    except (VerificationError, InvalidHashError):
        return False


# Hash fixo usado quando o usuário não existe, para o tempo de resposta não revelar isso.
_DUMMY_HASH = _ph.hash("bck-dummy-password-for-timing")


def dummy_verify() -> None:
    verify_password("x", _DUMMY_HASH)


def password_problems(password: str, username: str = "") -> list[str]:
    problems = []
    if len(password) < PASSWORD_MIN_LEN:
        problems.append(f"mínimo de {PASSWORD_MIN_LEN} caracteres")
    if password.lower() == password or password.upper() == password:
        problems.append("misture letras maiúsculas e minúsculas")
    if not any(c.isdigit() for c in password):
        problems.append("inclua pelo menos um número")
    if username and username.lower() in password.lower():
        problems.append("não use o nome de usuário na senha")
    if password.lower() in {"1234567890", "senha12345", "bckfinance1"}:
        problems.append("senha muito comum")
    return problems


# ---------------------------------------------------------------- tokens
def create_access_token(user_id: int, session_id: str) -> str:
    s = get_settings()
    now = datetime.now(UTC)
    payload = {
        "sub": str(user_id),
        "sid": session_id,
        "iat": now,
        "exp": now + timedelta(minutes=s.access_token_minutes),
        "typ": "access",
    }
    return jwt.encode(payload, s.jwt_secret, algorithm="HS256")


def create_purpose_token(user_id: int, purpose: str, minutes: int = 5) -> str:
    """Token curto para etapas intermediárias (ex.: login aguardando código 2FA)."""
    s = get_settings()
    now = datetime.now(UTC)
    return jwt.encode(
        {"sub": str(user_id), "typ": purpose, "iat": now, "exp": now + timedelta(minutes=minutes)},
        s.jwt_secret,
        algorithm="HS256",
    )


def decode_token(token: str, expected_type: str) -> dict:
    payload = jwt.decode(token, get_settings().jwt_secret, algorithms=["HS256"])
    if payload.get("typ") != expected_type:
        raise jwt.InvalidTokenError("tipo de token inválido")
    return payload


def new_refresh_token() -> tuple[str, str]:
    raw = secrets.token_urlsafe(48)
    return raw, hash_refresh(raw)


def hash_refresh(raw: str) -> str:
    key = get_settings().jwt_secret.encode()
    return hmac.new(key, raw.encode(), hashlib.sha256).hexdigest()


# ---------------------------------------------------------------- 2FA
def new_totp_secret() -> str:
    return pyotp.random_base32()


def totp_uri(secret: str, username: str) -> str:
    return pyotp.TOTP(secret).provisioning_uri(name=username, issuer_name="BCK Finance")


def verify_totp(secret: str, code: str) -> bool:
    code = (code or "").replace(" ", "")
    if not code.isdigit() or len(code) != 6:
        return False
    return pyotp.TOTP(secret).verify(code, valid_window=1)


def new_recovery_codes(n: int = 8) -> list[str]:
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    return ["-".join("".join(secrets.choice(alphabet) for _ in range(4)) for _ in range(3)) for _ in range(n)]


def normalize_recovery_code(code: str) -> str:
    return code.strip().upper().replace(" ", "")


# ---------------------------------------------------------------- criptografia de campos sensíveis
def _fernet() -> Fernet:
    hkdf = HKDF(algorithm=hashes.SHA256(), length=32, salt=b"bck-field-enc-v1", info=b"totp")
    key = hkdf.derive(get_settings().jwt_secret.encode())
    return Fernet(base64.urlsafe_b64encode(key))


def encrypt_field(value: str) -> str:
    return _fernet().encrypt(value.encode()).decode()


def decrypt_field(value: str) -> str:
    try:
        return _fernet().decrypt(value.encode()).decode()
    except InvalidToken as e:  # JWT_SECRET trocado: 2FA precisa ser reconfigurado
        raise ValueError("Não foi possível ler o segredo 2FA (JWT_SECRET foi alterado?)") from e
