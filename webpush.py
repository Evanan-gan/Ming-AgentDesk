"""Pure-cryptography RFC 8291 (aes128gcm) + RFC 8292 (VAPID ES256) Web Push sender.

Works natively with Chrome FCM, Firefox Autopush, and Apple iOS 16.4+ Safari Web Push
using `cryptography` and `aiohttp` with zero third-party notification services.
"""
import base64
import json
import os
import struct
import time
from urllib.parse import urlparse

from aiohttp import ClientSession, ClientTimeout
from config import ROOT, VAPID_SUBJECT
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

VAPID_FILE = ROOT / ".vapid_keys.json"
SUBS_FILE = ROOT / ".push_subscriptions.json"


def b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def b64url_decode(s: str) -> bytes:
    pad = "=" * (-len(s) % 4)
    return base64.urlsafe_b64decode(s + pad)


def load_or_create_vapid():
    if VAPID_FILE.is_file():
        try:
            d = json.loads(VAPID_FILE.read_text(encoding="utf-8"))
            if d.get("private_pem") and d.get("public_b64"):
                return d
        except Exception:
            pass
    priv = ec.generate_private_key(ec.SECP256R1())
    priv_pem = priv.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode("ascii")
    pub_bytes = priv.public_key().public_bytes(
        serialization.Encoding.X962,
        serialization.PublicFormat.UncompressedPoint,
    )
    data = {"private_pem": priv_pem, "public_b64": b64url_encode(pub_bytes)}
    tmp = VAPID_FILE.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    os.chmod(tmp, 0o600)
    tmp.replace(VAPID_FILE)
    os.chmod(VAPID_FILE, 0o600)
    return data


def get_vapid_public_key() -> str:
    return load_or_create_vapid()["public_b64"]


def _build_vapid_auth_header(endpoint: str, vapid_data: dict) -> str:
    parsed = urlparse(endpoint)
    aud = f"{parsed.scheme}://{parsed.netloc}"
    header = b64url_encode(json.dumps({"typ": "JWT", "alg": "ES256"}, separators=(",", ":")).encode())
    claims = b64url_encode(
        json.dumps(
            {"aud": aud, "exp": int(time.time()) + 43200, "sub": VAPID_SUBJECT},
            separators=(",", ":"),
        ).encode()
    )
    signing_input = f"{header}.{claims}".encode("ascii")
    priv = serialization.load_pem_private_key(vapid_data["private_pem"].encode("ascii"), password=None)
    der_sig = priv.sign(signing_input, ec.ECDSA(hashes.SHA256()))
    r, s = decode_dss_signature(der_sig)
    raw_sig = r.to_bytes(32, "big") + s.to_bytes(32, "big")
    jwt_token = f"{header}.{claims}.{b64url_encode(raw_sig)}"
    return f"vapid t={jwt_token}, k={vapid_data['public_b64']}"


def encrypt_aes128gcm(plaintext: bytes, ua_public_b64: str, auth_b64: str, salt: bytes = None, as_private=None) -> bytes:
    """RFC 8291 aes128gcm content encryption for Web Push."""
    ua_pub_bytes = b64url_decode(ua_public_b64)
    auth_secret = b64url_decode(auth_b64)
    ua_pub = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), ua_pub_bytes)

    if as_private is None:
        as_private = ec.generate_private_key(ec.SECP256R1())
    as_pub_bytes = as_private.public_key().public_bytes(
        serialization.Encoding.X962,
        serialization.PublicFormat.UncompressedPoint,
    )
    if salt is None:
        salt = os.urandom(16)

    shared_secret = as_private.exchange(ec.ECDH(), ua_pub)
    key_info = b"WebPush: info\x00" + ua_pub_bytes + as_pub_bytes
    ikm = HKDF(algorithm=hashes.SHA256(), length=32, salt=auth_secret, info=key_info).derive(shared_secret)
    cek = HKDF(algorithm=hashes.SHA256(), length=16, salt=salt, info=b"Content-Encoding: aes128gcm\x00").derive(ikm)
    nonce = HKDF(algorithm=hashes.SHA256(), length=12, salt=salt, info=b"Content-Encoding: nonce\x00").derive(ikm)

    padded = plaintext + b"\x02"
    ciphertext = AESGCM(cek).encrypt(nonce, padded, None)
    header = salt + struct.pack("!IB", 4096, len(as_pub_bytes)) + as_pub_bytes
    return header + ciphertext


def load_subscriptions() -> list:
    if not SUBS_FILE.is_file():
        return []
    try:
        d = json.loads(SUBS_FILE.read_text(encoding="utf-8"))
        return d if isinstance(d, list) else []
    except Exception:
        return []


def save_subscriptions(subs: list):
    tmp = SUBS_FILE.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(subs, ensure_ascii=False, indent=2), encoding="utf-8")
    os.chmod(tmp, 0o600)
    tmp.replace(SUBS_FILE)
    os.chmod(SUBS_FILE, 0o600)


def upsert_subscription(sub: dict, label: str = ""):
    endpoint = str(sub.get("endpoint") or "").strip()
    keys = sub.get("keys") or {}
    p256dh = str(keys.get("p256dh") or "").strip()
    auth = str(keys.get("auth") or "").strip()
    if not endpoint.startswith("https://") or not p256dh or not auth:
        raise ValueError("Invalid push subscription payload")
    ua_pub = b64url_decode(p256dh)
    if len(ua_pub) != 65 or ua_pub[0] != 4:
        raise ValueError("Invalid client public key")
    if len(b64url_decode(auth)) < 12:
        raise ValueError("Invalid client auth secret")

    subs = load_subscriptions()
    entry = {
        "endpoint": endpoint,
        "keys": {"p256dh": p256dh, "auth": auth},
        "label": (label or "Browser")[:48],
        "updated_at": int(time.time()),
    }
    replaced = False
    for i, existing in enumerate(subs):
        if existing.get("endpoint") == endpoint:
            subs[i] = entry
            replaced = True
            break
    if not replaced:
        subs.append(entry)
    save_subscriptions(subs)
    return subs


def remove_subscription(endpoint: str):
    ep = str(endpoint or "").strip()
    subs = [s for s in load_subscriptions() if s.get("endpoint") != ep]
    save_subscriptions(subs)
    return subs


async def push_to_all_devices(title: str, body: str, url: str = "/", tag: str = "ming-agentdesk"):
    subs = load_subscriptions()
    if not subs:
        return 0, 0, ["尚未订阅任何浏览器设备"]
    vapid = load_or_create_vapid()
    payload_bytes = json.dumps(
        {"title": title[:80], "body": body[:280], "url": url, "tag": tag},
        ensure_ascii=False,
    ).encode("utf-8")

    ok_count = 0
    dead_endpoints = []
    errors = []

    async with ClientSession(timeout=ClientTimeout(total=10)) as sess:
        for s in subs:
            ep = s["endpoint"]
            try:
                enc = encrypt_aes128gcm(payload_bytes, s["keys"]["p256dh"], s["keys"]["auth"])
                headers = {
                    "Authorization": _build_vapid_auth_header(ep, vapid),
                    "Content-Encoding": "aes128gcm",
                    "Content-Type": "application/octet-stream",
                    "TTL": "86400",
                    "Urgency": "high",
                }
                async with sess.post(ep, data=enc, headers=headers) as resp:
                    if resp.status in (200, 201, 202):
                        ok_count += 1
                    elif resp.status in (404, 410):
                        dead_endpoints.append(ep)
                        errors.append(f"{s.get('label', '设备')} 订阅已失效并清理")
                    else:
                        txt = (await resp.text())[:100]
                        errors.append(f"{s.get('label', '设备')}: HTTP {resp.status} {txt}")
            except Exception as exc:
                errors.append(f"{s.get('label', '设备')}: {exc}")

    if dead_endpoints:
        remaining = [s for s in load_subscriptions() if s.get("endpoint") not in dead_endpoints]
        save_subscriptions(remaining)

    return ok_count, len(subs), errors
