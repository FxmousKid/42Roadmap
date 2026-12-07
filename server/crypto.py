"""Keys, encryption at rest, pseudonymous ids and signed cookies.

Three independent keys are derived from ROADMAP_SECRET with HKDF-SHA256:
- the session key signs cookies (HMAC-SHA256);
- the data key encrypts every stored record (AES-256-GCM, associated data "table|uid");
- the id key turns a 42 user id into a pseudonymous uid and a separate statistics key (HMAC-SHA256).
"""
import base64
import hashlib
import hmac
import json
import os

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

NONCE_BYTES = 12


class CryptoError(Exception):
    """A sealed value failed authentication (tampered, wrong key or wrong associated data)."""


def _derive(secret, label):
    return HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=b"42roadmap/" + label).derive(secret)


def _b64(raw):
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _unb64(text):
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


class Keys:
    def __init__(self, secret):
        if len(secret) < 32:
            raise ValueError("the secret must hold at least 32 bytes")
        self._session_key = _derive(secret, b"session")
        self._aead = AESGCM(_derive(secret, b"data"))
        self._id_key = _derive(secret, b"ids")

    # ---- encryption at rest ----
    def seal(self, plaintext, aad):
        """Encrypt bytes with a fresh random nonce; the result is nonce + ciphertext + tag."""
        nonce = os.urandom(NONCE_BYTES)
        return nonce + self._aead.encrypt(nonce, plaintext, aad.encode())

    def open(self, blob, aad):
        """Decrypt what seal() produced with the same associated data, or raise CryptoError."""
        try:
            return self._aead.decrypt(blob[:NONCE_BYTES], blob[NONCE_BYTES:], aad.encode())
        except (InvalidTag, ValueError):
            raise CryptoError("sealed value failed authentication") from None

    # ---- pseudonymous ids ----
    def _hmac_hex(self, text):
        return hmac.new(self._id_key, text.encode(), hashlib.sha256).hexdigest()

    def uid(self, ft_id):
        """Storage key of a 42 user: HMAC(id_key, "user:" + id)."""
        return self._hmac_hex(f"user:{ft_id}")

    def stats_key(self, ft_id):
        """Key of a user's statistics snapshot, unlinkable to uid without the secret."""
        return self._hmac_hex(f"stats:{ft_id}")

    # ---- signed cookies ----
    def _mac(self, purpose, body):
        return hmac.new(self._session_key, f"{purpose}.{body}".encode(), hashlib.sha256).digest()

    def sign(self, purpose, payload):
        """Signed (not encrypted) token: base64url(json) "." base64url(mac). The purpose is bound in the MAC."""
        body = _b64(json.dumps(payload, separators=(",", ":")).encode())
        return f"{body}.{_b64(self._mac(purpose, body))}"

    def verify(self, purpose, token, now):
        """Payload of a token signed for this purpose and not expired ("exp" > now), else None."""
        body, _, mac = (token or "").partition(".")
        try:
            given = _unb64(mac)
            if not body or not hmac.compare_digest(given, self._mac(purpose, body)):
                return None
            payload = json.loads(_unb64(body))
        except (ValueError, TypeError):
            return None
        if not isinstance(payload, dict) or not isinstance(payload.get("exp"), (int, float)) or payload["exp"] <= now:
            return None
        return payload
