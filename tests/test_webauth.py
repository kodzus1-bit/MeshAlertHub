import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from webauth import Auth,COOKIE,password_ok
from web_config import migrate

class AuthTest(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.path=Path(self.temp.name)/"web-auth.json"
        self.code="s"*32
        self.auth=Auth(self.path,self.code,"10.0.0.0/24,127.0.0.0/8")
    def tearDown(self):
        self.temp.cleanup()
    def test_password_hash_persistence_and_no_reconfigure(self):
        self.auth.setup(self.code,"bardzo_dlugie_haslo","bardzo_dlugie_haslo")
        data=self.path.read_text()
        self.assertNotIn("bardzo_dlugie_haslo",data)
        self.assertNotIn(self.code,data)
        self.assertEqual(os.stat(self.path).st_mode & 0o777,0o600)
        self.assertEqual(json.loads(data)["iterations"],600000)
        a=Auth(self.path,self.code,"10.0.0.0/24")
        self.assertTrue(a.verify("bardzo_dlugie_haslo"))
        self.assertFalse(a.verify("niepoprawne_haslo"))
        with self.assertRaises(ValueError):a.setup(self.code,"inne_dluzsze_haslo","inne_dluzsze_haslo")
    def test_first_setup_guard_and_validation(self):
        with self.assertRaises(ValueError):self.auth.setup("nope","abcdef123456","abcdef123456")
        with self.assertRaises(ValueError):self.auth.setup(self.code,"short","short")
        with self.assertRaises(ValueError):self.auth.setup(self.code,"abcdef123456","inne_haslo")
        self.assertFalse(self.path.exists())
        self.assertFalse(password_ok("abc\n123456789"))
    def test_session_logout_expiry_restart(self):
        self.auth.setup(self.code,"abcdef123456","abcdef123456")
        c=self.auth.issue().split(";")[0]
        self.assertTrue(self.auth.authenticated(c))
        a=Auth(self.path,self.code,"10.0.0.0/24")
        self.assertFalse(a.authenticated(c))
        with patch("webauth.time.monotonic",return_value=10**12):self.assertFalse(self.auth.authenticated(c))
        c=self.auth.issue().split(";")[0]
        self.auth.logout(c)
        self.assertFalse(self.auth.authenticated(c))
    def test_remember_session_idle_and_absolute_limit(self):
        with patch("webauth.time.monotonic",return_value=100):
            ordinary=self.auth.issue(secure=True).split(";")[0]
            raw=self.auth.issue(secure=True,stay_signed_in=True)
            remembered=raw.split(";")[0]
            http=self.auth.issue(secure=False,stay_signed_in=True).split(";")[0]
        self.assertIn("Max-Age=86400",raw)
        self.assertIn("HttpOnly; SameSite=Strict",raw)
        self.assertIn("; Secure",raw)
        with patch("webauth.time.monotonic",return_value=1900):
            self.assertFalse(self.auth.authenticated(ordinary))
            self.assertFalse(self.auth.authenticated(http))
            self.assertTrue(self.auth.authenticated(remembered))
        with patch("webauth.time.monotonic",return_value=86499):
            self.assertTrue(self.auth.authenticated(remembered))
        with patch("webauth.time.monotonic",return_value=86500):
            self.assertFalse(self.auth.authenticated(remembered))
        self.auth.update_preferences({"remember_idle_minutes":1440})
        with patch("webauth.time.monotonic",return_value=100):
            c=self.auth.issue(secure=True,stay_signed_in=True).split(";")[0]
        with patch("webauth.time.monotonic",return_value=86499):
            self.assertTrue(self.auth.touch(c))
        with patch("webauth.time.monotonic",return_value=86500):
            self.assertFalse(self.auth.authenticated(c))

    def test_remember_session_configurable_and_logout(self):
        self.auth.update_preferences({"remember_idle_minutes":5})
        with patch("webauth.time.monotonic",return_value=100):
            c=self.auth.issue(secure=True,stay_signed_in=True).split(";")[0]
            d=self.auth.issue(secure=True,stay_signed_in=True).split(";")[0]
            self.assertIn("Max-Age=0",self.auth.logout(d,secure=True))
            self.assertFalse(self.auth.authenticated(d))
        with patch("webauth.time.monotonic",return_value=399):
            self.assertTrue(self.auth.authenticated(c))
        with patch("webauth.time.monotonic",return_value=400):
            self.assertFalse(self.auth.authenticated(c))
        for bad in (0,1441,True,"120"):
            with self.assertRaises(ValueError):self.auth.update_preferences({"remember_idle_minutes":bad})

    def test_normal_session_still_max_twelve_hours(self):
        self.auth.update_preferences({"idle_minutes":720})
        with patch("webauth.time.monotonic",return_value=100):
            raw=self.auth.issue(secure=True)
            plain=self.auth.issue(secure=False,stay_signed_in=True)
        for header in (raw,plain):
            self.assertIn("Max-Age=43200",header)
        c=raw.split(";")[0]
        with patch("webauth.time.monotonic",return_value=43299):
            self.assertTrue(self.auth.touch(c))
        with patch("webauth.time.monotonic",return_value=43300):
            self.assertFalse(self.auth.authenticated(c))

    def test_password_change_invalidates_all(self):
        self.auth.setup(self.code,"abcdef123456","abcdef123456")
        c,d=self.auth.issue().split(";")[0],self.auth.issue().split(";")[0]
        with self.assertRaises(ValueError):self.auth.change_password("wrong","haslo12345678","haslo12345678")
        self.auth.change_password("abcdef123456","haslo12345678","haslo12345678")
        self.assertFalse(self.auth.authenticated(c))
        self.assertFalse(self.auth.authenticated(d))
        self.assertTrue(self.auth.verify("haslo12345678"))
    def test_ip_allowlist_host_and_limits(self):
        self.assertTrue(self.auth.allowed("10.0.0.33"))
        self.assertTrue(self.auth.allowed("10.0.1.1"))
        self.auth.update_preferences({"allow_private":False})
        self.assertFalse(self.auth.allowed("10.0.1.1"))
        self.assertFalse(self.auth.allowed("8.8.8.8"))
        self.assertTrue(self.auth.host_allowed("10.0.0.17:8080",8080))
        self.assertFalse(self.auth.host_allowed("evil.example:8080",8080))
        self.assertFalse(self.auth.host_allowed("10.0.0.17:5555",8080))
        self.assertTrue(all(self.auth.limit("10.0.0.3") for _ in range(5)))
        self.assertFalse(self.auth.limit("10.0.0.3"))
    def test_corrupt_file_fails_closed(self):
        self.path.write_text("bad")
        with self.assertRaises(ValueError):Auth(self.path,self.code,"10.0.0.0/24")
    def test_migration_preserves_port_and_rotates_once(self):
        p=Path(self.temp.name)/"web.env"
        p.write_text("WEB_PASSWORD=old\nWEB_BIND=127.0.0.1\nWEB_PORT=8000\n")
        migrate(p)
        old=p.read_text()
        self.assertIn("WEB_BIND=0.0.0.0",old)
        self.assertIn("WEB_PORT=8000",old)
        self.assertNotIn("WEB_PASSWORD",old)
        self.assertIn("WEB_ALLOWED_NETWORKS=127.0.0.0/8",old)
        migrate(p)
        self.assertEqual(old,p.read_text())
        migrate(p,reset=True)
        self.assertNotEqual(old,p.read_text())
