"""crypto.py: AES-GCM round trip and tamper detection, HMAC ids, signed cookies."""
import os
import unittest

import support  # noqa: F401  (puts the repo on sys.path)
from server.crypto import CryptoError, Keys


class SealTest(unittest.TestCase):
    def setUp(self):
        self.keys = Keys(os.urandom(32))

    def test_round_trip(self):
        blob = self.keys.seal(b'{"level": 9.4}', "intra_cache|abc")
        self.assertEqual(self.keys.open(blob, "intra_cache|abc"), b'{"level": 9.4}')
        self.assertNotIn(b"level", blob)

    def test_fresh_nonce_each_time(self):
        a, b = self.keys.seal(b"same", "t|u"), self.keys.seal(b"same", "t|u")
        self.assertNotEqual(a, b)
        self.assertNotEqual(a[:12], b[:12])

    def test_tampered_ciphertext_is_refused(self):
        blob = bytearray(self.keys.seal(b"plan state", "plans|u1"))
        for i in (0, 12, len(blob) - 1):          # nonce, ciphertext, tag
            bad = bytearray(blob)
            bad[i] ^= 1
            with self.assertRaises(CryptoError):
                self.keys.open(bytes(bad), "plans|u1")
        with self.assertRaises(CryptoError):
            self.keys.open(bytes(blob[:-1]), "plans|u1")
        with self.assertRaises(CryptoError):
            self.keys.open(b"short", "plans|u1")

    def test_associated_data_binds_table_and_uid(self):
        blob = self.keys.seal(b"x", "plans|u1")
        for aad in ("plans|u2", "revisions|u1", ""):
            with self.assertRaises(CryptoError):
                self.keys.open(blob, aad)

    def test_other_secret_cannot_open(self):
        blob = self.keys.seal(b"x", "t|u")
        with self.assertRaises(CryptoError):
            Keys(os.urandom(32)).open(blob, "t|u")

    def test_secret_too_short(self):
        with self.assertRaises(ValueError):
            Keys(b"short")


class IdsTest(unittest.TestCase):
    def test_uid_is_stable_and_pseudonymous(self):
        secret = os.urandom(32)
        a, b = Keys(secret), Keys(secret)
        self.assertEqual(a.uid(900042), b.uid(900042))
        self.assertEqual(len(a.uid(900042)), 64)
        self.assertNotIn("900042", a.uid(900042))
        self.assertNotEqual(a.uid(900042), a.uid(900043))
        self.assertNotEqual(a.uid(900042), Keys(os.urandom(32)).uid(900042))

    def test_stats_key_is_unlinkable_to_uid(self):
        keys = Keys(os.urandom(32))
        self.assertNotEqual(keys.stats_key(900042), keys.uid(900042))
        self.assertEqual(keys.stats_key(900042), keys.stats_key(900042))


class CookieTest(unittest.TestCase):
    def setUp(self):
        self.keys = Keys(os.urandom(32))

    def test_sign_and_verify(self):
        token = self.keys.sign("session", {"uid": "u", "login": "dev-student", "exp": 200})
        self.assertEqual(self.keys.verify("session", token, 100), {"uid": "u", "login": "dev-student", "exp": 200})

    def test_expired(self):
        token = self.keys.sign("session", {"uid": "u", "exp": 200})
        self.assertIsNone(self.keys.verify("session", token, 200))

    def test_purpose_is_bound(self):
        token = self.keys.sign("oauth", {"state": "s", "exp": 200})
        self.assertIsNone(self.keys.verify("session", token, 100))

    def test_tampering(self):
        token = self.keys.sign("session", {"uid": "u", "login": "dev-student", "exp": 200})
        body, mac = token.split(".")
        forged = self.keys.sign("session", {"uid": "u", "login": "admin", "exp": 200}).split(".")[0]
        for bad in (f"{forged}.{mac}", f"{body}.{mac[:-2]}AA", f"{body}.", body, "", None, "x.y", "é.é",
                    Keys(os.urandom(32)).sign("session", {"uid": "u", "exp": 200})):
            self.assertIsNone(self.keys.verify("session", bad, 100), bad)

    def test_needs_numeric_exp(self):
        self.assertIsNone(self.keys.verify("session", self.keys.sign("session", {"uid": "u"}), 0))
        self.assertIsNone(self.keys.verify("session", self.keys.sign("session", ["exp"]), 0))


if __name__ == "__main__":
    unittest.main()
