"""Notificações Web Push (padrão aberto, gratuito): funciona no iPhone (iOS 16.4+, app instalado
na Tela de Início), Android, Windows e Mac sem serviço pago.

Implementa a criptografia de mensagem RFC 8291 (aes128gcm) e a identificação VAPID RFC 8292 usando
apenas bibliotecas que o projeto já usa (cryptography, PyJWT, httpx).

Chaves VAPID: lidas de BCK_VAPID_PRIVATE_KEY / BCK_VAPID_PUBLIC_KEY se definidas; caso contrário são
geradas uma única vez e guardadas no banco (chave privada cifrada com a chave derivada de JWT_SECRET).
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import os
import time
from dataclasses import dataclass
from urllib.parse import urlsplit

import httpx
import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from sqlalchemy.orm import Session

from ..config import get_settings
from ..models import AppSetting
from ..security import decrypt_field, encrypt_field

log = logging.getLogger("bck.push")

# Só serviços de push conhecidos (evita que o servidor seja usado para requisições arbitrárias)
ALLOWED_PUSH_HOSTS = (
    "web.push.apple.com",
    ".push.apple.com",
    "fcm.googleapis.com",
    "updates.push.services.mozilla.com",
    ".notify.windows.com",
)


def b64u(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def b64u_dec(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def endpoint_allowed(endpoint: str) -> bool:
    try:
        u = urlsplit(endpoint)
    except ValueError:
        return False
    if u.scheme != "https" or not u.hostname or u.port not in (None, 443):
        return False
    host = u.hostname.lower()
    return any(host == h.lstrip(".") or (h.startswith(".") and host.endswith(h)) for h in ALLOWED_PUSH_HOSTS)


# ---------------------------------------------------------------- chaves VAPID
@dataclass
class Vapid:
    private_key: ec.EllipticCurvePrivateKey
    public_b64: str


def _pub_bytes(pk: ec.EllipticCurvePrivateKey) -> bytes:
    return pk.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)


def _from_raw_private(raw: bytes) -> ec.EllipticCurvePrivateKey:
    return ec.derive_private_key(int.from_bytes(raw, "big"), ec.SECP256R1())


def get_vapid(db: Session) -> Vapid:
    env_priv = os.environ.get("BCK_VAPID_PRIVATE_KEY", "").strip()
    if env_priv:
        pk = _from_raw_private(b64u_dec(env_priv))
        return Vapid(pk, b64u(_pub_bytes(pk)))
    row = db.get(AppSetting, "_vapid")
    if row and row.value.get("private_enc"):
        pk = _from_raw_private(b64u_dec(decrypt_field(row.value["private_enc"])))
        return Vapid(pk, b64u(_pub_bytes(pk)))
    pk = ec.generate_private_key(ec.SECP256R1())
    raw = pk.private_numbers().private_value.to_bytes(32, "big")
    db.add(AppSetting(key="_vapid", value={"private_enc": encrypt_field(b64u(raw)), "public": b64u(_pub_bytes(pk))}))
    db.flush()
    return Vapid(pk, b64u(_pub_bytes(pk)))


def vapid_header(v: Vapid, endpoint: str) -> str:
    u = urlsplit(endpoint)
    s = get_settings()
    sub = s.public_url if s.public_url.startswith("https://") else "mailto:suporte@bck.invalid"
    token = jwt.encode({"aud": f"{u.scheme}://{u.netloc}", "exp": int(time.time()) + 12 * 3600, "sub": sub}, v.private_key, algorithm="ES256")
    return f"vapid t={token}, k={v.public_b64}"


# ---------------------------------------------------------------- criptografia RFC 8291
def _hkdf(salt: bytes, ikm: bytes, info: bytes, length: int) -> bytes:
    prk = hmac.new(salt, ikm, hashlib.sha256).digest()
    return hmac.new(prk, info + b"\x01", hashlib.sha256).digest()[:length]


def encrypt(payload: bytes, p256dh_b64: str, auth_b64: str, *, salt: bytes | None = None, as_private: ec.EllipticCurvePrivateKey | None = None) -> bytes:
    ua_public = b64u_dec(p256dh_b64)
    auth_secret = b64u_dec(auth_b64)
    if len(ua_public) != 65 or len(auth_secret) < 16:
        raise ValueError("chaves da inscrição inválidas")
    as_private = as_private or ec.generate_private_key(ec.SECP256R1())
    as_public = _pub_bytes(as_private)
    ua_key = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), ua_public)
    ecdh_secret = as_private.exchange(ec.ECDH(), ua_key)
    ikm = _hkdf(auth_secret, ecdh_secret, b"WebPush: info\x00" + ua_public + as_public, 32)
    salt = salt or os.urandom(16)
    cek = _hkdf(salt, ikm, b"Content-Encoding: aes128gcm\x00", 16)
    nonce = _hkdf(salt, ikm, b"Content-Encoding: nonce\x00", 12)
    rs = 4096
    if len(payload) + 17 > rs:
        raise ValueError("mensagem grande demais para push")
    ciphertext = AESGCM(cek).encrypt(nonce, payload + b"\x02", None)  # registro único (delimitador 0x02)
    header = salt + rs.to_bytes(4, "big") + bytes([len(as_public)]) + as_public
    return header + ciphertext


# ---------------------------------------------------------------- envio
@dataclass
class SendResult:
    ok: bool
    gone: bool  # inscrição expirada/removida: apagar
    status: int
    error: str | None = None


def send(v: Vapid, endpoint: str, p256dh: str, auth: str, message: dict, *, ttl: int = 24 * 3600, client: httpx.Client | None = None) -> SendResult:
    if not endpoint_allowed(endpoint):
        return SendResult(False, True, 0, "serviço de push não permitido")
    body = encrypt(json.dumps(message, ensure_ascii=False).encode(), p256dh, auth)
    headers = {
        "Authorization": vapid_header(v, endpoint),
        "Content-Encoding": "aes128gcm",
        "Content-Type": "application/octet-stream",
        "TTL": str(ttl),
        "Urgency": "normal",
    }
    own = client is None
    client = client or httpx.Client(timeout=15)
    try:
        r = client.post(endpoint, content=body, headers=headers)
    except httpx.HTTPError as e:
        return SendResult(False, False, 0, str(e)[:200])
    finally:
        if own:
            client.close()
    if r.status_code in (200, 201, 202, 204):
        return SendResult(True, False, r.status_code)
    return SendResult(False, r.status_code in (404, 410), r.status_code, r.text[:200])


def public_key(db: Session) -> str:
    return get_vapid(db).public_b64


__all__ = ["get_vapid", "send", "encrypt", "endpoint_allowed", "public_key"]
