"""Notificações Web Push: inscrição, validação de serviço, criptografia RFC 8291 e envio pelo worker."""
import hashlib
import hmac

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.db import SessionLocal
from app.models import Notification, PushSubscription
from app.services import webpush


def _device():
    ua = ec.generate_private_key(ec.SECP256R1())
    pub = ua.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    auth = b"0123456789abcdef"
    return ua, webpush.b64u(pub), webpush.b64u(auth), auth


def _decrypt(body: bytes, ua, auth: bytes) -> bytes:
    """Lado do aparelho (RFC 8291), escrito à parte para conferir a cifragem do servidor."""
    salt, rs, idlen = body[:16], int.from_bytes(body[16:20], "big"), body[20]
    as_pub = body[21 : 21 + idlen]
    ct = body[21 + idlen :]
    assert rs == 4096
    ua_pub = ua.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    secret = ua.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), as_pub))

    def hk(salt_, ikm, info, n):
        prk = hmac.new(salt_, ikm, hashlib.sha256).digest()
        return hmac.new(prk, info + b"\x01", hashlib.sha256).digest()[:n]

    ikm = hk(auth, secret, b"WebPush: info\x00" + ua_pub + as_pub, 32)
    cek = hk(salt, ikm, b"Content-Encoding: aes128gcm\x00", 16)
    nonce = hk(salt, ikm, b"Content-Encoding: nonce\x00", 12)
    pt = AESGCM(cek).decrypt(nonce, ct, None)
    assert pt.endswith(b"\x02")
    return pt[:-1]


def test_encryption_roundtrip():
    ua, p256dh, auth_b64, auth = _device()
    msg = "Parcela 2 vence hoje — R$ 300,00".encode()
    assert _decrypt(webpush.encrypt(msg, p256dh, auth_b64), ua, auth) == msg


def test_endpoint_allowlist():
    assert webpush.endpoint_allowed("https://web.push.apple.com/QW1hZ2U")
    assert webpush.endpoint_allowed("https://fcm.googleapis.com/fcm/send/abc")
    assert not webpush.endpoint_allowed("https://169.254.169.254/latest")
    assert not webpush.endpoint_allowed("https://web.push.apple.com.evil.example/x")
    assert not webpush.endpoint_allowed("http://web.push.apple.com/x")
    assert not webpush.endpoint_allowed("https://web.push.apple.com:8443/x")


def test_config_and_subscribe(kiko):
    r = kiko.get("/api/push/config")
    assert r.status_code == 200
    key = r.json()["public_key"]
    assert len(webpush.b64u_dec(key)) == 65
    assert kiko.get("/api/push/config").json()["public_key"] == key  # chave estável
    assert "_vapid" not in kiko.get("/api/settings").json()  # chave privada nunca sai pela API

    _, p256dh, auth_b64, _ = _device()
    bad = kiko.post("/api/push/subscribe", json={"endpoint": "https://evil.example/push/1", "keys": {"p256dh": p256dh, "auth": auth_b64}})
    assert bad.status_code == 400
    bad_keys = kiko.post("/api/push/subscribe", json={"endpoint": "https://web.push.apple.com/abc123", "keys": {"p256dh": "A" * 87, "auth": auth_b64}})
    assert bad_keys.status_code == 400
    ok = kiko.post("/api/push/subscribe", json={"endpoint": "https://web.push.apple.com/abc123", "keys": {"p256dh": p256dh, "auth": auth_b64}, "device_name": "iPhone · App instalado"})
    assert ok.status_code == 201
    again = kiko.post("/api/push/subscribe", json={"endpoint": "https://web.push.apple.com/abc123", "keys": {"p256dh": p256dh, "auth": auth_b64}})
    assert again.status_code == 201 and again.json()["id"] == ok.json()["id"]  # sem duplicar aparelho
    devices = kiko.get("/api/push/config").json()["devices"]
    assert [d["endpoint_host"] for d in devices] == ["web.push.apple.com"]


def test_worker_pushes_new_notifications(kiko, monkeypatch):
    from app import worker

    ua, p256dh, auth_b64, auth = _device()
    kiko.post("/api/push/subscribe", json={"endpoint": "https://fcm.googleapis.com/fcm/send/dev-2", "keys": {"p256dh": p256dh, "auth": auth_b64}})
    gone_ua, gp, ga, _ = _device()
    kiko.post("/api/push/subscribe", json={"endpoint": "https://fcm.googleapis.com/fcm/send/expired", "keys": {"p256dh": gp, "auth": ga}})

    sent = []
    real_send = webpush.send

    def fake_send(v, endpoint, p, a, message, **kw):
        body = webpush.encrypt(b"{}", p, a)  # garante que a cifragem roda com as chaves reais
        assert body
        hdr = webpush.vapid_header(v, endpoint)
        assert hdr.startswith("vapid t=") and f"k={v.public_b64}" in hdr
        sent.append((endpoint, message))
        if endpoint.endswith("expired"):
            return webpush.SendResult(False, True, 410)
        return webpush.SendResult(True, False, 201)

    monkeypatch.setattr(webpush, "send", fake_send)
    with SessionLocal() as db:
        db.query(Notification).filter(Notification.pushed_at.is_(None)).update({"pushed_at": worker.now_utc()})
        worker.notify(db, "lembrete", "Compromisso em 1 hora", "Conferir comprovantes", "test-push-1", "event", None)
        db.commit()
        worker.push_notifications(db)
        db.commit()
        n = db.query(Notification).filter_by(dedupe_key="test-push-1").one()
        assert n.pushed_at is not None
        endpoints = {s.endpoint for s in db.query(PushSubscription)}
    msgs = [m for e, m in sent if e.endswith("dev-2")]
    assert msgs and msgs[0]["title"] == "Compromisso em 1 hora" and msgs[0]["url"] == "/#/agenda"
    assert "https://fcm.googleapis.com/fcm/send/expired" not in endpoints  # inscrição expirada removida
    # rodar de novo não reenvia
    sent.clear()
    with SessionLocal() as db:
        worker.push_notifications(db)
        db.commit()
    assert sent == []
    monkeypatch.setattr(webpush, "send", real_send)


def test_unsubscribe(kiko):
    r = kiko.post("/api/push/unsubscribe", json={"endpoint": "https://web.push.apple.com/abc123"})
    assert r.status_code == 200
    assert all(d["endpoint_host"] != "web.push.apple.com" for d in kiko.get("/api/push/config").json()["devices"])
