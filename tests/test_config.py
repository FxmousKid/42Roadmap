"""config.py: defaults, fail-fast checks and the dev-mode rules."""
import base64
import os
import unittest

import support  # noqa: F401
from server import config

SECRET = base64.b64encode(os.urandom(32)).decode()
PROD = {"ROADMAP_BASE_URL": "https://roadmap.example.test", "FT_CLIENT_ID": "id", "FT_CLIENT_SECRET": "secret",
        "ROADMAP_SECRET": SECRET}


class ConfigTest(unittest.TestCase):
    def test_policy_version(self):
        self.assertEqual(config.POLICY_VERSION, "2026-12-07")

    def test_production_needs_every_secret(self):
        for name in ("FT_CLIENT_ID", "FT_CLIENT_SECRET", "ROADMAP_SECRET"):
            env = dict(PROD)
            del env[name]
            with self.assertRaises(config.ConfigError) as ctx:
                config.load(env)
            self.assertIn(name, str(ctx.exception))

    def test_production_values(self):
        cfg = config.load(dict(PROD, ROADMAP_ADMIN_LOGINS=" Dev-Student, ,other ", FT_RATE_PER_SECOND="3",
                               FT_RATE_PER_HOUR="600", PORT="5000", HOST="0.0.0.0", ROADMAP_DB="x/roadmap.sqlite"))
        self.assertEqual(cfg.admin_logins, frozenset({"dev-student", "other"}))
        self.assertEqual((cfg.rate_per_second, cfg.rate_per_hour, cfg.port, cfg.host), (3.0, 600, 5000, "0.0.0.0"))
        self.assertTrue(cfg.secure)
        self.assertEqual(cfg.redirect_uri, "https://roadmap.example.test/auth/callback")
        self.assertEqual(cfg.allowed_hosts, {"roadmap.example.test"})
        self.assertEqual(cfg.allowed_origins, {"https://roadmap.example.test"})
        self.assertTrue(os.path.isabs(cfg.db_path))
        self.assertEqual(cfg.contact, config.DEFAULT_CONTACT)
        self.assertFalse(cfg.dev_login)

    def test_defaults(self):
        cfg = config.load(PROD)
        self.assertEqual((cfg.rate_per_second, cfg.rate_per_hour, cfg.port, cfg.host), (2.0, 1200, 4242, "127.0.0.1"))
        self.assertTrue(cfg.db_path.endswith(os.path.join("var", "roadmap.sqlite")))

    def test_secret_must_be_long_base64(self):
        for bad in (base64.b64encode(b"x" * 16).decode(), "not base64 at all!"):
            with self.assertRaises(config.ConfigError):
                config.load(dict(PROD, ROADMAP_SECRET=bad))
        urlsafe = base64.urlsafe_b64encode(b"\xfb" * 32).decode().rstrip("=")
        self.assertEqual(config.load(dict(PROD, ROADMAP_SECRET=urlsafe)).secret, b"\xfb" * 32)

    def test_base_url_shape(self):
        for bad in ("roadmap.example.test", "ftp://roadmap.example.test", "https://roadmap.example.test/app"):
            with self.assertRaises(config.ConfigError):
                config.load(dict(PROD, ROADMAP_BASE_URL=bad))
        self.assertEqual(config.load(dict(PROD, ROADMAP_BASE_URL="https://roadmap.example.test/")).base_url,
                         "https://roadmap.example.test")

    def test_bad_numbers(self):
        for name, value in (("FT_RATE_PER_SECOND", "fast"), ("FT_RATE_PER_HOUR", "0"), ("PORT", "-1")):
            with self.assertRaises(config.ConfigError):
                config.load(dict(PROD, **{name: value}))

    def test_dev_login_refused_off_localhost(self):
        with self.assertRaises(config.ConfigError):
            config.load(dict(PROD, ROADMAP_DEV_LOGIN="1"))

    def test_dev_mode_without_secrets(self):
        with self.assertLogs("server.config", "WARNING"):
            cfg = config.load({"ROADMAP_DEV_LOGIN": "1"})
        self.assertEqual(cfg.base_url, "http://localhost:4242")
        self.assertEqual(cfg.secret, config.dev_secret())
        self.assertFalse(cfg.ft_configured)
        self.assertFalse(cfg.secure)
        self.assertEqual(cfg.allowed_hosts, {"localhost", "127.0.0.1"})
        self.assertEqual(cfg.allowed_origins, {"http://localhost:4242", "http://127.0.0.1:4242"})

    def test_missing_secret_is_fatal_outside_dev(self):
        with self.assertRaises(config.ConfigError):
            config.load({"ROADMAP_BASE_URL": "http://localhost:4242", "FT_CLIENT_ID": "id", "FT_CLIENT_SECRET": "s"})


if __name__ == "__main__":
    unittest.main()
